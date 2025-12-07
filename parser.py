import pandas as pd
from io import BytesIO

def parse_file(file_bytes: bytes, filename: str):
    """
    Recebe bytes do arquivo + nome e retorna um DataFrame padronizado.
    Suporta: CSV, XLS, XLSX
    """

    if filename.lower().endswith(".csv"):
        df = pd.read_csv(BytesIO(file_bytes), sep=None, engine="python")

    elif filename.lower().endswith((".xls", ".xlsx")):
        df = pd.read_excel(BytesIO(file_bytes))

    else:
        raise ValueError("Formato não suportado. Envie CSV, XLS ou XLSX.")

    # Limpeza básica: remove colunas vazias
    df = df.dropna(axis=1, how="all")

    # Remove linhas completamente vazias
    df = df.dropna(how="all")

    return df
