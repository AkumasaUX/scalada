"""Proxy SOCKS5 para o celular.

Veio do proxy.py do Akmgen-Win. O painel já sabe usar proxy HTTP (e, com senha, pela ponte dele);
o que faltava era SOCKS5, que o Android não aceita de jeito nenhum: todo proxy SOCKS5 passa pela
ponte do painel, que fala HTTP com o celular e SOCKS5 com o proxy.

Aqui ficam só as peças que a ponte do painel usa (conectar_socks5) e o teste do proxy
(testar_socks5), porque o painel testa cada proxy antes de pôr no celular.
"""
import socket
import struct

PREFIXO = "socks5://"


def eh_socks(proxy):
    """O proxy é SOCKS5? (a lista do painel guarda "socks5://ip:porta[:usuário:senha]")"""
    return bool(proxy) and proxy.lower().startswith(PREFIXO)


def sem_prefixo(proxy):
    """"socks5://1.2.3.4:1080:zé:123" -> "1.2.3.4:1080:zé:123"."""
    return proxy[len(PREFIXO):] if eh_socks(proxy) else proxy


def conectar_socks5(host, porta, usuario, senha, destino, porta_destino, timeout=20):
    """Abre uma conexão ao destino PASSANDO pelo proxy SOCKS5. Devolve o socket já pronto.

    Levanta OSError se o proxy recusar (a ponte do painel trata como proxy que não respondeu).
    """
    s = socket.create_connection((host, porta), timeout=timeout)
    try:
        metodos = b"\x02\x00" if usuario else b"\x00"   # 2 = usuário/senha, 0 = sem senha
        s.sendall(bytes([5, len(metodos)]) + metodos)
        resp = s.recv(2)
        if len(resp) < 2 or resp[0] != 5:
            raise OSError("o proxy não respondeu como SOCKS5")
        if resp[1] == 2:
            if not usuario:
                raise OSError("o proxy pede usuário e senha")
            u, p = usuario.encode(), senha.encode()
            s.sendall(b"\x01" + bytes([len(u)]) + u + bytes([len(p)]) + p)
            r = s.recv(2)
            if len(r) < 2 or r[1] != 0:
                raise OSError("usuário ou senha do proxy recusados")
        elif resp[1] != 0:
            raise OSError("o proxy recusou o jeito de entrar")
        alvo = destino.encode()
        s.sendall(b"\x05\x01\x00\x03" + bytes([len(alvo)]) + alvo + struct.pack(">H", porta_destino))
        r = s.recv(4)
        if len(r) < 2 or r[1] != 0:
            raise OSError(f"o proxy não conseguiu chegar em {destino}")
        tipo = r[3] if len(r) > 3 else 1
        resto = {1: 4, 4: 16}.get(tipo)
        if resto is None:                      # endereço por nome: o 1º byte é o tamanho
            resto = s.recv(1)[0]
        s.recv(resto + 2)                      # endereço + porta de quem respondeu: não usamos
        s.settimeout(None)
        return s
    except Exception:
        try:
            s.close()
        except OSError:
            pass
        raise


def testar_socks5(proxy, timeout=8, destino="api.ipify.org"):
    """IP com que este proxy SOCKS5 sai na internet, ou "" se ele não funcionar."""
    from .adb_utils import AkmgenErro  # noqa: F401  (mantém o pacote coeso para o PyInstaller)
    try:
        ip, porta, usuario, senha = partes(proxy)
    except (ValueError, IndexError):
        return ""
    try:
        s = conectar_socks5(ip, porta, usuario, senha, destino, 80, timeout=timeout)
    except OSError:
        return ""
    try:
        s.settimeout(timeout)
        s.sendall(f"GET / HTTP/1.1\r\nHost: {destino}\r\nConnection: close\r\n\r\n".encode())
        dados = b""
        while len(dados) < 4096:
            pedaco = s.recv(1024)
            if not pedaco:
                break
            dados += pedaco
    except OSError:
        return ""
    finally:
        try:
            s.close()
        except OSError:
            pass
    corpo = dados.split(b"\r\n\r\n", 1)[-1].decode(errors="replace").strip()
    corpo = corpo.splitlines()[-1].strip() if corpo else ""
    partes_ip = corpo.split(".")
    if len(partes_ip) == 4 and all(p.isdigit() and int(p) < 256 for p in partes_ip):
        return corpo
    return ""


def partes(proxy):
    """"socks5://ip:porta[:usuário:senha]" -> (ip, porta, usuário, senha)."""
    pedacos = sem_prefixo(proxy).split(":")
    return pedacos[0], int(pedacos[1]), (pedacos[2] if len(pedacos) > 2 else ""), ":".join(pedacos[3:])


def main(argv=None):
    """python -m akmgen.proxy socks5://ip:porta:usuário:senha [...]  (testa cada um)"""
    import argparse
    p = argparse.ArgumentParser(description="Teste de proxy SOCKS5 — Akmgen")
    p.add_argument("proxies", nargs="+", help="socks5://ip:porta[:usuário:senha]")
    args = p.parse_args(argv)
    bons = 0
    for proxy in args.proxies:
        ip = testar_socks5(proxy if eh_socks(proxy) else PREFIXO + proxy)
        print(f"  {proxy}: {'sai em ' + ip if ip else 'não respondeu'}")
        bons += bool(ip)
    print(f"{bons}/{len(args.proxies)} funcionando.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
