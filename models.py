from sqlalchemy import Column, Integer, String, Float, Date, Boolean, UniqueConstraint
from database import Base


class Transaction(Base):
    __tablename__ = "transactions"

    id = Column(Integer, primary_key=True, index=True)

    # Dados principais
    purchase_date = Column(Date, index=True)
    description = Column(String, index=True)
    category = Column(String, index=True)

    # Valores
    amount_brl = Column(Float)
    amount_usd = Column(Float, default=0)
    exchange_rate = Column(Float, default=0)

    # Parcelamento
    is_installment = Column(Boolean, default=False)
    installment_number = Column(Integer, nullable=True)
    total_installments = Column(Integer, nullable=True)

    # Identificadores únicos
    origin_hash = Column(String, index=True)          # hash único da compra
    installment_hash = Column(String, unique=True)     # hash único da parcela (compra + nº parcela)

    # Informações auxiliares
    source_file = Column(String, index=True)           # arquivo de origem
    month_ref = Column(String, index=True)             # ano-mês da parcela (YYYY-MM)
    notes = Column(String, nullable=True)

    # Garantia de unicidade por compra + número da parcela
    __table_args__ = (
        UniqueConstraint(
            "origin_hash",
            "installment_number",
            name="unique_installment_per_purchase"
        ),
    )
