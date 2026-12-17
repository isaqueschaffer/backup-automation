"""Operações liberadas por conta: o super admin escolhe, por grupo, o que o ADMIN da conta pode fazer. O bloqueio é o
teto da conta inteira (vale para o ADMIN, o VISUALIZADOR e o LEITURA dela) e nunca vale para o super admin, que tem
acesso a tudo em qualquer conta. Fica em `contas.operacoes_bloqueadas` (lista dos grupos BLOQUEADOS: grupo novo nasce
liberado). Ver, consultar, testar conexão e escolher os próprios e-mails não entram: são sempre liberados.

Cada rota de escrita do grupo recebe `dependencies=[operacao("<grupo>")]` (ou `operacao(grupo, base)` quando a rota
usa outra dependência de contexto, como o get_contexto_visualizador)."""
from typing import Dict, Iterable, List

# chave -> (rótulo, o que inclui). A ordem é a da tela da conta.
GRUPOS_OPERACAO: Dict[str, tuple] = {
    "clientes": ("Clientes/Setores", "Criar, editar e excluir; vincular máquinas; ordem da fila"),
    "maquinas": ("Máquinas", "Criar, editar, renomear e excluir; gerar nova chave do agente"),
    "equipamentos": ("Equipamentos e câmeras", "Cadastrar, editar e excluir equipamentos; câmeras, planilha, imagem de referência, avisos do PABX"),
    "backups": ("Backups", "Fazer backup agora, backup em fila, parar a fila e reenviar o e-mail do relatório"),
    "agentes": ("Reiniciar agentes", "Reiniciar o agente de uma máquina ou de todas"),
    "usuarios": ("Usuários da conta", "Criar e editar usuários"),
    "notificacoes": ("Notificações da conta", "Tipos ligados, câmeras, OLTs e centrais que avisam, notificações personalizadas"),
    "dashboards": ("Dashboards e links públicos", "Editar o dashboard do Cliente e criar, mudar ou revogar o link público"),
    "glpi": ("Chamados GLPI", "Ligar a entidade, abrir chamados, lançar horas e configurar os chamados automáticos"),
    "alarmes": ("Comandos de alarme", "Armar e desarmar as centrais de alarme"),
    "onus": ("Provisionar ONUs", "Autorizar e configurar ONUs nas OLTs FiberHome (WAN PPPoE/DHCP ou bridge)"),
}


def validar_grupos(grupos: Iterable[str]) -> List[str]:
    """Lista sem repetição, na ordem de GRUPOS_OPERACAO; grupo desconhecido = ValueError."""
    grupos = list(grupos or [])
    desconhecidos = [g for g in grupos if g not in GRUPOS_OPERACAO]
    if desconhecidos:
        raise ValueError(f"Operação desconhecida: {desconhecidos[0]}")
    return [g for g in GRUPOS_OPERACAO if g in set(grupos)]


def bloqueadas_da_conta(conta) -> frozenset:
    """Grupos bloqueados de uma conta (ignora valores que não são grupos conhecidos)."""
    valor = getattr(conta, "operacoes_bloqueadas", None) or []
    return frozenset(g for g in valor if g in GRUPOS_OPERACAO) if isinstance(valor, list) else frozenset()
