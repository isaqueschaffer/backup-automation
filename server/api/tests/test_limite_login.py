"""Limite de tentativas por IP (item 6.7 do relatório de conformidade de 14/12/2026).

Cobre a chave do limite (IPv6 vale pelo /64, IPv4 mapeado vale como o IPv4) e a limpeza das chaves vencidas
da memória do `LimitadorJanela`. O relógio é trocado por um falso: nenhum teste espera de verdade.
"""
import threading

import pytest

from services.dashboards import compartilhamento as comp
from services.dashboards.compartilhamento import LimitadorJanela, chave_limite_ip


class Relogio:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def relogio(monkeypatch):
    r = Relogio()
    monkeypatch.setattr(comp.time, "monotonic", r)
    return r


@pytest.mark.parametrize("entrada, esperado", [
    ("2001:db8:1:2:aaaa:bbbb:cccc:dddd", "2001:db8:1:2::/64"),
    ("2001:db8:1:2::1", "2001:db8:1:2::/64"),
    ("2001:0DB8:0001:0002:0000:0000:0000:0001", "2001:db8:1:2::/64"),
    ("::ffff:1.2.3.4", "1.2.3.4"),
    ("::ffff:102:304", "1.2.3.4"),
    ("203.0.113.9", "203.0.113.9"),
    ("fe80::1%eth0", "fe80::/64"),
    ("desconhecido", "desconhecido"),
    ("", ""),
    ("não é ip", "não é ip"),
])
def test_chave_limite_ip(entrada, esperado):
    assert chave_limite_ip(entrada) == esperado


def test_enderecos_do_mesmo_64_dividem_o_limite(relogio):
    lim = LimitadorJanela(maximo=3, janela_s=300)
    for fim in ("1", "2", "3"):
        lim.registrar(chave_limite_ip(f"2001:db8:1:2::{fim}"))
    assert not lim.disponivel(chave_limite_ip("2001:db8:1:2:ffff:ffff:ffff:ffff"))
    # outro /64 e outro IPv4 continuam livres
    assert lim.disponivel(chave_limite_ip("2001:db8:1:3::1"))
    assert lim.disponivel(chave_limite_ip("203.0.113.9"))


def test_ipv4_mapeado_conta_como_o_ipv4(relogio):
    lim = LimitadorJanela(maximo=2, janela_s=300)
    lim.registrar(chave_limite_ip("1.2.3.4"))
    lim.registrar(chave_limite_ip("::ffff:1.2.3.4"))
    assert not lim.disponivel(chave_limite_ip("1.2.3.4"))


def test_disponivel_nao_cria_entrada(relogio):
    lim = LimitadorJanela(maximo=3, janela_s=300)
    for i in range(50):
        assert lim.disponivel(f"10.0.0.{i}")
    assert lim.total_chaves() == 0


def test_chave_some_quando_a_fila_esvazia(relogio):
    lim = LimitadorJanela(maximo=3, janela_s=300, varredura_s=10**9)  # sem varredura periódica
    lim.registrar("a")
    assert lim.total_chaves() == 1
    relogio.t += 301
    assert lim.disponivel("a")
    assert lim.total_chaves() == 0


def test_varredura_apaga_chaves_ociosas_sem_chegar_a_5000(relogio):
    lim = LimitadorJanela(maximo=3, janela_s=300, varredura_s=60)
    for i in range(20):
        lim.registrar(f"10.0.0.{i}")
    assert lim.total_chaves() == 20
    relogio.t += 301           # todas vencidas; ninguém consulta essas chaves de novo
    lim.registrar("novo")      # qualquer chamada dispara a varredura periódica
    assert lim.total_chaves() == 1
    assert lim.disponivel("novo")


def test_varredura_mantem_chaves_ainda_dentro_da_janela(relogio):
    lim = LimitadorJanela(maximo=1, janela_s=300, varredura_s=60)
    lim.registrar("velha")
    relogio.t += 250
    lim.registrar("recente")
    relogio.t += 100           # velha venceu (350 s); recente tem 100 s
    assert lim.disponivel("velha")
    assert not lim.disponivel("recente")
    assert lim.total_chaves() == 1


def test_varredura_respeita_o_intervalo(relogio):
    lim = LimitadorJanela(maximo=3, janela_s=10, varredura_s=1000)
    lim.registrar("a")
    relogio.t += 20            # vencida, mas a varredura só roda a cada 1000 s
    lim.registrar("b")
    assert lim.total_chaves() == 2
    relogio.t += 1000
    lim.registrar("c")
    assert lim.total_chaves() == 1


def test_limite_continua_valendo_na_janela(relogio):
    lim = LimitadorJanela(maximo=2, janela_s=300)
    lim.registrar("x")
    lim.registrar("x")
    assert not lim.disponivel("x")
    relogio.t += 301
    assert lim.disponivel("x")


def test_thread_safe_com_registros_concorrentes():
    lim = LimitadorJanela(maximo=10_000, janela_s=300, varredura_s=0.001)
    erros = []

    def trabalho(n):
        try:
            for i in range(500):
                lim.registrar(f"t{n}-{i % 20}")
                lim.disponivel(f"t{n}-{i % 20}")
        except Exception as e:  # pragma: no cover
            erros.append(e)

    ts = [threading.Thread(target=trabalho, args=(n,)) for n in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not erros
    assert lim.total_chaves() == 8 * 20
