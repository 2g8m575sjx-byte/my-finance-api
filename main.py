from fastapi import FastAPI, UploadFile, File, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session
from datetime import datetime
from typing import List
import pandas as pd

from database import SessionLocal, engine
from models import Base, Transaction
from parser import parse_c6_invoice

# -----------------------------------------------------------------------------
# Inicialização da aplicação
# -----------------------------------------------------------------------------
app = FastAPI(
    title="Meu Finance App",
    version="1.0.0",
    description="Backend para gestão de despesas pessoais."
)

# -----------------------------------------------------------------------------
# CORS – permite que o front (V0) acesse o backend
# -----------------------------------------------------------------------------
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# -----------------------------------------------------------------------------
# Criar tabelas automaticamente ao iniciar (IMPORTANTE p/ Railway)
# -----------------------------------------------------------------------------
@app.on_event("startup")
def startup():
    print("➡️ Criando tabelas no SQLite...")
    Base.metadata.create_all(bind=engine)
    print("✔️ Tabelas prontas.")


# -----------------------------------------------------------------------------
# Dependency – criar sessão de DB por request
# -----------------------------------------------------------------------------
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# -----------------------------------------------------------------------------
# Rota raiz — teste rápido
# -----------------------------------------------------------------------------
@app.get("/")
def root():
    return {"status": "ok", "message": "Backend rodando com sucesso!"}


# -----------------------------------------------------------------------------
# UPLOAD DE FATURA C6
# -----------------------------------------------------------------------------
@app.post("/upload")
async def upload_files(files: List[UploadFile] = File(...), db: Session = Depends(get_db)):
    results = []

    for file in files:

        # Ler o Excel
        df = pd.read_excel(file.file)

        # Validar e extrair as colunas da fatura
        try:
            transactions = parse_c6_invoice(df)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Erro ao processar {file.filename}: {str(e)}")

        inserted = 0
        skipped = 0
        preview_rows = []

        for t in transactions:

            # Evita duplicações com base em:
            # data + descrição + valor + número da parcela
            exists = db.query(Transaction).filter_by(
                purchase_date=t["purchase_date"],
                description=t["description"],
                amount_brl=t["amount_brl"],
                installment_number=t["installment_number"],
            ).first()

            if exists:
                skipped += 1
                continue

            # Criar objeto da transação
            tx = Transaction(
                purchase_date=t["purchase_date"],
                description=t["description"],
                category=t["category"],
                amount_brl=t["amount_brl"],
                is_installment=t["is_installment"],
                installment_number=t["installment_number"],
                total_installments=t["total_installments"],
                source_file=file.filename,
                month_ref=t["month_ref"],
            )

            db.add(tx)
            inserted += 1

            if len(preview_rows) < 5:
                preview_rows.append(t)

        db.commit()

        results.append({
            "filename": file.filename,
            "rows": len(transactions),
            "inserted": inserted,
            "skipped": skipped,
            "preview": preview_rows
        })

    return {"files": results}


# -----------------------------------------------------------------------------
# RESUMO MENSAL (para gráficos e dashboards)
# -----------------------------------------------------------------------------
@app.get("/summary/month/{year_month}")
def summary_month(year_month: str, db: Session = Depends(get_db)):
    """
    Formato do parâmetro: '2025-10'
    """

    try:
        datetime.strptime(year_month, "%Y-%m")
    except:
        raise HTTPException(status_code=400, detail="Formato inválido. Use YYYY-MM.")

    # Buscar todas transações do mês escolhido
    rows = db.query(Transaction).filter(Transaction.month_ref == year_month).all()

    if not rows:
        return {
            "expenses": 0,
            "refunds": 0,
            "net_total": 0,
            "by_category": {},
            "daily": {},
            "items": []
        }

    # Cálculo de despesas e estornos
    expenses = sum(r.amount_brl for r in rows if r.amount_brl > 0)
    refunds = abs(sum(r.amount_brl for r in rows if r.amount_brl < 0))
    net_total = expenses - refunds

    # Agrupamento por categoria
    categories = {}
    for r in rows:
        categories[r.category] = categories.get(r.category, 0) + r.amount_brl

    # Evolução diária
    daily = {}
    for r in rows:
        day = r.purchase_date.day
        daily[day] = daily.get(day, 0) + r.amount_brl

    # Listagem detalhada
    items = [
        {
            "date": r.purchase_date.strftime("%Y-%m-%d"),
            "description": r.description,
            "category": r.category,
            "amount": r.amount_brl,
            "installment": f"{r.installment_number}/{r.total_installments}" if r.is_installment else "À vista"
        }
        for r in rows
    ]

    return {
        "expenses": round(expenses, 2),
        "refunds": round(refunds, 2),
        "net_total": round(net_total, 2),
        "by_category": categories,
        "daily": daily,
        "items": items
    }
