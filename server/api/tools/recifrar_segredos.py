"""Recifra com a chave Fernet atual todas as senhas cifradas do banco (rotação da FERNET_KEY).

PROCEDIMENTO PARA TROCAR A CHAVE (sem perder nenhuma senha):
  1. Gerar a chave nova:  python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
  2. No Dokploy (Backend, aba Environment): FERNET_KEY = <chave nova> e FERNET_KEYS_ANTIGAS = <chave que estava em
     FERNET_KEY> (várias separadas por vírgula, se já houve outras trocas). Redeploy do Backend: dali em diante tudo
     que for gravado usa a chave nova e o que está no banco continua abrindo pela antiga.
  3. Conferir (só conta, não altera):  python tools/recifrar_segredos.py --dry-run
  4. Recifrar de verdade:              python tools/recifrar_segredos.py
     (rodar na pasta server/api, com as mesmas variáveis de ambiente do Backend, ex.: no terminal do container)
  5. Rodar o --dry-run de novo: "recifrados" deve dar 0 em todas as colunas. Só então tirar a chave antiga de
     FERNET_KEYS_ANTIGAS e fazer novo redeploy. Guarde a chave antiga até conferir (ela é o único jeito de abrir
     o que não foi recifrado). Faça backup do banco antes do passo 4.
O script é idempotente e nunca altera o que não abre com nenhuma chave ("ilegiveis": texto puro legado ou chave perdida).
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main() -> int:
    parser = argparse.ArgumentParser(description="Recifra os segredos do banco com a FERNET_KEY atual.")
    parser.add_argument("--dry-run", action="store_true", help="só conta o que seria recifrado; não grava nada")
    args = parser.parse_args()

    from database import SessionLocal
    from services.recifrar_segredos import recifrar_tudo

    with SessionLocal() as db:
        resultado = recifrar_tudo(db, dry_run=args.dry_run)

    print("SIMULAÇÃO (nada foi gravado)" if args.dry_run else "RECIFRADO e gravado")
    for coluna, c in resultado.items():
        print(f"  {coluna:<30} já na chave atual: {c['ja_na_chave_atual']:>5}  "
              f"{'a recifrar' if args.dry_run else 'recifrados'}: {c['recifrados']:>5}  ilegíveis: {c['ilegiveis']:>5}")
    if any(c["ilegiveis"] for c in resultado.values()):
        print("Atenção: há valores que não abrem com nenhuma chave (texto puro legado ou chave perdida); foram mantidos.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
