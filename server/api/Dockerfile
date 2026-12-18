# Imagem do Backend usada pelo Dokploy (tipo de build "Dockerfile", desde 18/12/2026; antes Railpack).
# Ordem pensada para o cache de camadas do Docker da VM: as dependências só são reinstaladas quando o
# requirements.txt muda; um deploy que só mexe no código copia os arquivos e termina em poucos segundos.
# Python 3.11, o mesmo que o Railpack usava (RAILPACK_PYTHON_VERSION) e o do CI.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# psycopg2-binary, bcrypt e cryptography vêm como wheels prontas: não precisa de gcc nem de libpq-dev
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN mkdir -p /data/backups

# A porta pode ser trocada pela variável PORT (o Railpack usava ${PORT:-8000}). Um processo só: as tarefas de
# fundo do main.py foram pensadas para 1 worker.
ENV PORT=8000
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}"]
