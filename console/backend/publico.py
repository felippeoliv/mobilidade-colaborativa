"""API pública do app do passageiro (PWA em /passageiro/): só leitura, sem login, sem dado pessoal.
Rotas em /api/publico/*. A conexão e o schema vêm do app (sempre a fonte ao vivo)."""
from fastapi import APIRouter

router = APIRouter(prefix="/api/publico")

_conexao = None


def configurar(conexao):
    """Recebe do app o gerenciador de conexão (já no schema da fonte da requisição). Evita import circular."""
    global _conexao
    _conexao = conexao
