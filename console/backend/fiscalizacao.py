"""Fiscalização das operadoras para a Prefeitura: paradas longas, atraso e quilometragem pelo GPS.
Rotas em /api/fiscalizacao/* (exigem login do console, como o resto de /api/)."""
from fastapi import APIRouter

router = APIRouter(prefix="/api/fiscalizacao")

_conexao = None


def configurar(conexao):
    """Recebe do app o gerenciador de conexão (já no schema da fonte da requisição). Evita import circular."""
    global _conexao
    _conexao = conexao
