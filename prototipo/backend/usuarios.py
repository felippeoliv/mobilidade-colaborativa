#!/usr/bin/env python3
"""Gerencia quem entra no Monitor Colaborativo.

  .venv/bin/python backend/usuarios.py criar <login> "<Nome>"     # gera e mostra uma senha forte uma vez
  .venv/bin/python backend/usuarios.py senha <login>              # troca a senha (gera nova)
  .venv/bin/python backend/usuarios.py listar
  .venv/bin/python backend/usuarios.py desativar <login>
"""
import os, secrets, sys
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [RAIZ, os.path.join(RAIZ, "pipeline")]
from backend.seguranca import gerar_hash  # noqa: E402
from p6_carregar import conectar, garantir_esquema  # noqa: E402


def main(args):
    con = conectar()
    with con:
        garantir_esquema(con)
        cmd = args[0] if args else "listar"
        if cmd == "listar":
            for r in con.execute("SELECT login, nome, ativo, criado_em FROM usuarios ORDER BY login"):
                print(*r, sep="\t")
        elif cmd in ("criar", "senha"):
            login = args[1]
            senha = secrets.token_urlsafe(12)
            if cmd == "criar":
                con.execute("INSERT INTO usuarios (login, nome, senha_hash) VALUES (%s,%s,%s)", (login, args[2], gerar_hash(senha)))
            else:
                con.execute("UPDATE usuarios SET senha_hash = %s, ativo = true WHERE login = %s", (gerar_hash(senha), login))
                con.execute("DELETE FROM sessoes WHERE login = %s", (login,))
            print(f"login: {login}\nsenha: {senha}")
        elif cmd == "desativar":
            con.execute("UPDATE usuarios SET ativo = false WHERE login = %s", (args[1],))
            con.execute("DELETE FROM sessoes WHERE login = %s", (args[1],))
            print("desativado")


if __name__ == "__main__":
    main(sys.argv[1:])
