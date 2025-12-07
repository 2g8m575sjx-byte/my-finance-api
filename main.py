from fastapi import FastAPI, UploadFile, File, Depends, HTTPException, Path
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session
from datetime import datetime, date
from dateutil.relativedelta import relativedelta
from typing import List, Dict, Any, Optional
from io import BytesIO
import pandas as pd

from database import SessionLocal
from models import Transaction


# -----------------------------------------------------------------------------
# Inicialização do FastAPI
# -----------------------------------------------------------------------------

app = FastAPI(title="Meu Finance App - Backend Local")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_db():
    """Sessão de banco para rotas FastAPI."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# -----------------------------------------------------------------------------
# Funções auxiliares
# -----------------------------------------------------------------------------


def parse_brl(value) -> float | None:
    """Converte 'R$ 1.234,56' → float."""
    if value is None:
        return None

    if isinstance(value, (int, float)):
        return float(value)

    text = str(value).strip()

    if not text:
        return None

    text = text.replace("R$", "").replace(" ", "")
    text = text.replace(".", "").replace(",", ".")

    try:
        return float(text)
    except ValueError:
        return None


def parse_date(value) -> date | None:
    """Converte 'dd/mm/yyyy' → date."""
    if value is None:
        return None

    if isinstance(value, date):
        return value

    if isinstance(value, datetime):
        return value.date()

    text = str(value).strip()
    if not text:
        return None

    for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass

    return None


def parse_installment(value: Any) -> tuple[bool, int | None, int | None]:
    """Interpreta '1/3', '2/10', '-', '', etc."""
    if value is None:
        return False, None, None

    text = str(value).strip()
    if text in ("", "-", "0", "0/0"):
        return False, None, None

    if "/" in text:
        try:
            current, total = text.split("/")
            return True, int(current), int(total)
        except Exception:
            return False, None, None

    return False, None, None


# -----------------------------------------------------------------------------
# Endpoint raiz
# -----------------------------------------------------------------------------

@app.get("/")
def root():
    return {"status": "ok", "message": "Meu Finance App Backend rodando."}


# -----------------------------------------------------------------------------
# UPLOAD da fatura
# -----------------------------------------------------------------------------

@app.post("/upload")
async def upload_files(
    files: List[UploadFile] = File(...),
    db: Session = Depends(get_db),
):
    required_columns = [
        "Data de compra",
        "Categoria",
        "Descrição",
        "Parcela",
        "Valor (em R$)",
    ]

    results = []

    for upload in files:
        content = await upload.read()

        # Ler CSV ou XLSX
        try:
            if upload.filename.lower().endswith(".csv"):
                df = pd.read_csv(BytesIO(content))
            else:
                df = pd.read_excel(BytesIO(content))
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Erro ao ler arquivo: {e}")

        # Validar colunas obrigatórias
        missing = [c for c in required_columns if c not in df.columns]
        if missing:
            raise HTTPException(
                status_code=400,
                detail=f"Arquivo {upload.filename} está faltando colunas: {missing}",
            )

        inserted = 0
        skipped = 0
        preview = []

        # Processar cada linha
        for _, row in df.iterrows():
            purchase_date = parse_date(row["Data de compra"])
            amount_brl = parse_brl(row["Valor (em R$)"])
            description = str(row["Descrição"]).strip()
            category = str(row["Categoria"]).strip() if row["Categoria"] else None

            if not purchase_date or not description or amount_brl is None:
                skipped += 1
                continue

            is_installment, current_installment, total_installments = parse_installment(
                row["Parcela"]
            )

            # ============================================================
            # CASO 1 → Compra à vista
            # ============================================================
            if not is_installment:
                month_ref = purchase_date.strftime("%Y-%m")

                exists = (
                    db.query(Transaction)
                    .filter_by(
                        description=description,
                        amount_brl=amount_brl,
                        is_installment=False,
                        month_ref=month_ref,
                    )
                    .first()
                )
                if exists:
                    skipped += 1
                    continue

                tx = Transaction(
                    purchase_date=purchase_date,
                    description=description,
                    category=category,
                    amount_brl=amount_brl,
                    is_installment=False,
                    installment_number=None,
                    total_installments=None,
                    source_file=upload.filename,
                    month_ref=month_ref,
                )
                db.add(tx)
                inserted += 1

                if len(preview) < 3:
                    preview.append({
                        "purchase_date": purchase_date.strftime("%Y-%m-%d"),
                        "description": description,
                        "category": category,
                        "amount_brl": amount_brl,
                        "is_installment": False,
                        "month_ref": month_ref,
                        "is_refund": amount_brl < 0,
                    })
                continue

            # ============================================================
            # CASO 2 → Compra parcelada
            # ============================================================
            if total_installments is None:
                # Falha no parse → trata como à vista
                month_ref = purchase_date.strftime("%Y-%m")
                tx = Transaction(
                    purchase_date=purchase_date,
                    description=description,
                    category=category,
                    amount_brl=amount_brl,
                    is_installment=False,
                    installment_number=None,
                    total_installments=None,
                    source_file=upload.filename,
                    month_ref=month_ref,
                )
                db.add(tx)
                inserted += 1
                continue

            # Criar TODAS as parcelas futuras (opção A escolhida)
            for n in range(1, total_installments + 1):
                parcel_date = purchase_date + relativedelta(months=n - 1)
                month_ref = parcel_date.strftime("%Y-%m")

                exists = (
                    db.query(Transaction)
                    .filter_by(
                        description=description,
                        amount_brl=amount_brl,
                        installment_number=n,
                        total_installments=total_installments,
                        month_ref=month_ref,
                    )
                    .first()
                )
                if exists:
                    continue

                tx = Transaction(
                    purchase_date=purchase_date,
                    description=description,
                    category=category,
                    amount_brl=amount_brl,
                    is_installment=True,
                    installment_number=n,
                    total_installments=total_installments,
                    source_file=upload.filename,
                    month_ref=month_ref,
                )
                db.add(tx)
                inserted += 1

                if len(preview) < 3 and n == current_installment:
                    preview.append({
                        "purchase_date": purchase_date.strftime("%Y-%m-%d"),
                        "description": description,
                        "category": category,
                        "amount_brl": amount_brl,
                        "is_installment": True,
                        "installment_number": n,
                        "total_installments": total_installments,
                        "month_ref": month_ref,
                        "is_refund": amount_brl < 0,
                    })

        db.commit()

        results.append({
            "filename": upload.filename,
            "rows_read": len(df),
            "inserted": inserted,
            "skipped": skipped,
            "preview": preview,
        })

    return {"files": results}


# -----------------------------------------------------------------------------
# RESUMO MENSAL (MVP)
# -----------------------------------------------------------------------------

@app.get("/summary/month/{month}")
def summary_month(
    month: str = Path(..., description="Formato: YYYY-MM"),
    db: Session = Depends(get_db)
):
    """Resumo mensal completo (totais, categorias, transações)."""

    try:
        datetime.strptime(month, "%Y-%m")
    except ValueError:
        raise HTTPException(
            status_code=400, detail="Formato inválido. Use YYYY-MM"
        )

    txs = db.query(Transaction).filter(Transaction.month_ref == month).all()

    if not txs:
        return {
            "month": month,
            "summary": {
                "total_expenses": 0.0,
                "total_refunds": 0.0,
                "net_total": 0.0,
            },
            "by_category": {},
            "transactions": []
        }

    total_expenses = sum(t.amount_brl for t in txs if t.amount_brl > 0)
    total_refunds = sum(t.amount_brl for t in txs if t.amount_brl < 0)
    net_total = total_expenses + total_refunds

    # categorias
    category_totals: Dict[str, float] = {}
    for t in txs:
        cat = t.category or "Sem categoria"
        category_totals.setdefault(cat, 0.0)
        category_totals[cat] += t.amount_brl

    # transações formatadas
    tx_list = []
    for t in txs:
        tx_list.append({
            "id": t.id,
            "purchase_date": t.purchase_date.strftime("%Y-%m-%d"),
            "description": t.description,
            "category": t.category,
            "amount_brl": t.amount_brl,
            "is_refund": t.amount_brl < 0,
            "is_installment": t.is_installment,
            "installment_number": t.installment_number,
            "total_installments": t.total_installments,
            "month_ref": t.month_ref,
            "source_file": t.source_file
        })

    return {
        "month": month,
        "summary": {
            "total_expenses": round(total_expenses, 2),
            "total_refunds": round(total_refunds, 2),
            "net_total": round(net_total, 2),
        },
        "by_category": {
            cat: round(v, 2) for cat, v in category_totals.items()
        },
        "transactions": tx_list
    }


# -----------------------------------------------------------------------------
# PREVISÃO FUTURA DE PARCELADAS
# -----------------------------------------------------------------------------

@app.get("/summary/future")
def summary_future(
    start_month: Optional[str] = None,
    months_ahead: int = 12,
    db: Session = Depends(get_db)
):
    """
    Retorna o comprometimento futuro apenas com PARCELAS.
    """

    # Definir mês base
    if start_month:
        try:
            start_date = datetime.strptime(start_month, "%Y-%m").date()
            start_date = start_date.replace(day=1)
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail="start_month inválido. Use YYYY-MM"
            )
    else:
        today = date.today()
        start_date = today.replace(day=1)

    # Gerar lista de meses futuros
    month_keys = []
    current = start_date
    for _ in range(months_ahead):
        month_keys.append(current.strftime("%Y-%m"))
        current += relativedelta(months=1)

    # Buscar somente parcelas futuras desses meses
    txs = (
        db.query(Transaction)
        .filter(
            Transaction.is_installment == True,
            Transaction.amount_brl > 0,
            Transaction.month_ref.in_(month_keys)
        )
        .all()
    )

    months_data: Dict[str, Dict[str, Any]] = {}

    for m in month_keys:
        months_data[m] = {
            "installment_expenses": 0.0,
            "by_category": {}
        }

    for t in txs:
        m = t.month_ref

        months_data[m]["installment_expenses"] += t.amount_brl

        cat = t.category or "Sem categoria"
        months_data[m]["by_category"].setdefault(cat, 0.0)
        months_data[m]["by_category"][cat] += t.amount_brl

    # montar saída
    months_output = []
    for m in month_keys:
        values = months_data[m]
        months_output.append({
            "month": m,
            "installment_expenses": round(values["installment_expenses"], 2),
            "by_category": {
                cat: round(v, 2) for cat, v in values["by_category"].items()
            }
        })

    return {
        "start_month": month_keys[0],
        "end_month": month_keys[-1],
        "months_ahead": months_ahead,
        "months": months_output
    }
