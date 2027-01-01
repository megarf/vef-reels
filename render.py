#!/usr/bin/env python3
"""VEF Reels - robô de vídeo.
Busca no VEF a lista de lojas e o roteiro de cada uma, monta o vídeo vertical 1080x1920
(voz feminina pt-BR, legendas PT/EN e música) com ffmpeg e devolve o MP4 ao VEF, que envia ao responsável."""
import asyncio, io, json, os, subprocess, sys, tempfile, textwrap, time, urllib.parse
import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageFilter

BASE = os.environ.get('VEF_URL', 'https://megabi.com.br/VEF/').rstrip('/') + '/'
KEY = os.environ['VEF_KEY']
SO_LOJA = os.environ.get('SO_LOJA', '').strip()
TESTE = os.environ.get('TESTE', '') == '1'
FORCAR = os.environ.get('FORCAR', '') == '1'
TTS = os.environ.get('TTS', 'edge')
W, H, FPS = 1080, 1920, 30
BG = (15, 23, 42)

def api(acao, _tent=6, **p):
    p.update({'a': 'wa_hook', 'loja': 'mega-tech', 'reels': acao, 'k': KEY})
    ult = None
    for tent in range(_tent):
        try:
            r = requests.get(BASE + 'api.php', params=p, timeout=(30, 180))
            try:
                j = r.json()
            except Exception:
                raise RuntimeError(f'VEF {acao}: resposta inválida ({r.status_code})')
            if not j.get('ok'):
                raise RuntimeError(f'VEF {acao}: {j.get("erro")}')
            return j
        except requests.exceptions.RequestException as e:
            ult = e; print(f'  VEF {acao}: tentativa {tent + 1} sem conexão ({type(e).__name__})'); time.sleep(min(15 * (tent + 1), 45) if _tent > 1 else 0)
    raise RuntimeError(f'VEF {acao}: sem conexão com o servidor ({str(ult)[:80]})')


ACENTO = (250, 204, 21)
HERE = os.path.dirname(os.path.abspath(__file__))

def fonte(tam, peso='xb'):
    nome = {'xb': 'Poppins-ExtraBold.ttf', 'sb': 'Poppins-SemiBold.ttf', 'md': 'Poppins-Medium.ttf'}[peso]
    for f in (os.path.join(HERE, 'fonts', nome), '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'):
        if os.path.exists(f):
            return ImageFont.truetype(f, tam)
    return ImageFont.load_default()

def hex_rgb(h, padrao=(168, 68, 105)):
    try:
        h = h.lstrip('#'); return tuple(int(h[k:k + 2], 16) for k in (0, 2, 4))
    except Exception:
        return padrao

def vivo(c):
    if lum(c) < 0.42:
        v = (124, 58, 237)
        return tuple(int(c[i] * 0.35 + v[i] * 0.65) for i in range(3))
    return c

def lum(c): return (0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]) / 255

def quebra(d, txt, ft, larg):
    linhas, atual = [], ''
    for pal in txt.split():
        t = (atual + ' ' + pal).strip()
        if d.textlength(t, font=ft) <= larg or not atual:
            atual = t
        else:
            linhas.append(atual); atual = pal
    if atual: linhas.append(atual)
    return linhas

def texto(d, txt, y, tam, cor, peso='xb', larg=960, max_linhas=2, x0=60, alinha='c', sombra=True):
    """desenha texto quebrado em linhas; devolve o y logo abaixo"""
    ft = fonte(tam, peso)
    linhas = quebra(d, txt, ft, larg)
    while len(linhas) > max_linhas and tam > 24:
        tam -= 3; ft = fonte(tam, peso); linhas = quebra(d, txt, ft, larg)
    passo = int(tam * 1.22)
    for i, l in enumerate(linhas[:max_linhas]):
        w = d.textlength(l, font=ft)
        x = x0 + (larg - w) / 2 if alinha == 'c' else x0
        if sombra: d.text((x + 3, y + i * passo + 4), l, font=ft, fill=(0, 0, 0, 140))
        d.text((x, y + i * passo), l, font=ft, fill=cor)
    return y + len(linhas[:max_linhas]) * passo

def cover(im, w, h):
    return ImageOps.fit(im.convert('RGB'), (w, h), Image.LANCZOS)

def fundo(foto, acento):
    """foto ampliada e desfocada + escurecida + brilho da cor da loja embaixo"""
    if foto is not None:
        b = cover(foto, W, H).filter(ImageFilter.GaussianBlur(45))
        b = Image.eval(b, lambda v: int(v * 0.5))
    else:
        b = Image.new('RGB', (W, H), BG)
    g = Image.new('RGB', (W, H), acento)
    m = Image.linear_gradient('L').resize((W, H))          # preto em cima, branco embaixo
    m = m.point(lambda v: int(v * 0.85))
    return Image.composite(g, b, m)

def cartao(foto, w_max=940, h_max=860, raio=54):
    f = ImageOps.exif_transpose(foto).convert('RGB')
    esc = min(w_max / f.width, h_max / f.height)
    f = f.resize((max(1, int(f.width * esc)), max(1, int(f.height * esc))), Image.LANCZOS)
    pad = 60
    base = Image.new('RGBA', (f.width + pad * 2, f.height + pad * 2), (0, 0, 0, 0))
    sombra = Image.new('RGBA', base.size, (0, 0, 0, 0))
    ImageDraw.Draw(sombra).rounded_rectangle((pad, pad + 18, pad + f.width, pad + f.height + 18), raio, fill=(0, 0, 0, 170))
    sombra = sombra.filter(ImageFilter.GaussianBlur(28))
    base.alpha_composite(sombra)
    m = Image.new('L', f.size, 0); ImageDraw.Draw(m).rounded_rectangle((0, 0, f.width, f.height), raio, fill=255)
    f.putalpha(m); base.alpha_composite(f, (pad, pad))
    return base

def progresso(d, k, tot, acento):
    larg = (W - 120 - (tot - 1) * 14) // tot
    for i in range(tot):
        x = 60 + i * (larg + 14)
        d.rounded_rectangle((x, 64, x + larg, 74), 5, fill=(255, 255, 255, 235 if i < k else 70))

def topo(d, loja):
    ft = fonte(32, 'sb'); t = loja.upper(); w = d.textlength(t, font=ft) + len(t) * 3
    x = (W - w) / 2
    for ch in t:
        d.text((x, 96), ch, font=ft, fill=(255, 255, 255, 235)); x += d.textlength(ch, font=ft) + 3

def pilula(d, txt, y, tam, fundo_cor, cor_txt, pad=44):
    ft = fonte(tam, 'xb'); w = d.textlength(txt, font=ft); h = int(tam * 1.45)
    x = (W - (w + pad * 2)) / 2
    d.rounded_rectangle((x + 4, y + 8, x + w + pad * 2 + 4, y + h + 8), h // 2, fill=(0, 0, 0, 110))
    d.rounded_rectangle((x, y, x + w + pad * 2, y + h), h // 2, fill=fundo_cor)
    d.text((x + pad, y + (h - tam) / 2 - tam * 0.18), txt, font=ft, fill=cor_txt)

def camada_item(loja, k, tot, nome, preco, pt, en, acento):
    ui = Image.new('RGBA', (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(ui)
    progresso(d, k, tot, acento); topo(d, loja)
    # selo com o número
    d.ellipse((58, 214, 198, 354), fill=acento + (255,), outline=(255, 255, 255, 255), width=8)
    ft = fonte(84, 'xb'); n = str(k); w = d.textlength(n, font=ft)
    d.text((128 - w / 2, 232), n, font=ft, fill=(255, 255, 255, 255) if lum(acento) < 0.62 else (20, 20, 30, 255))
    # painel inferior
    d.rounded_rectangle((50, 1135, W - 50, 1625), 56, fill=(8, 12, 24, 185))
    y = texto(d, nome, 1165, 56, (255, 255, 255, 255), 'xb', larg=940, max_linhas=2)
    pilula(d, preco, y + 14, 78, (250, 204, 21, 255), (20, 20, 30, 255))
    y2 = texto(d, pt, 1445, 40, (255, 255, 255, 255), 'sb', larg=900, max_linhas=2, x0=90)
    texto(d, en, y2 + 8, 34, (253, 224, 120, 255), 'md', larg=900, max_linhas=2, x0=90, sombra=False)
    return ui

HOOKS = [("5 achados que você precisa ver", "5 finds you have to see"),
         ("Qual será o seu favorito?", "Which one will be your favorite?"),
         ("O número 3 vai te surpreender", "Number 3 will surprise you"),
         ("Olha o que chegou hoje!", "Look what just arrived!")]

def quadro_intro(loja, fotos, acento, hook):
    im = fundo(fotos[0] if fotos else None, acento).convert('RGBA')
    ui = Image.new('RGBA', (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(ui)
    topo(d, loja)
    # cinco cartas misteriosas (fotos desfocadas com "?")
    n = max(1, len(fotos)); gap = 18; lw = (W - 100 - gap * (n - 1)) // n; lh = int(lw * 1.45); y0 = 1080
    for i in range(n):
        x = 50 + i * (lw + gap)
        t = cover(fotos[i], lw, lh).filter(ImageFilter.GaussianBlur(14)).convert('RGBA')
        t = Image.eval(t, lambda v: v) if False else t
        m = Image.new('L', (lw, lh), 0); ImageDraw.Draw(m).rounded_rectangle((0, 0, lw, lh), 30, fill=255)
        veu = Image.new('RGBA', (lw, lh), (0, 0, 0, 90)); t.alpha_composite(veu); t.putalpha(m)
        ui.alpha_composite(t, (x, y0))
        dd = ImageDraw.Draw(ui); ft = fonte(96, 'xb'); w = dd.textlength('?', font=ft)
        dd.text((x + (lw - w) / 2, y0 + lh / 2 - 70), '?', font=ft, fill=(255, 255, 255, 240))
    d = ImageDraw.Draw(ui)
    y = texto(d, hook[0], 380, 116, (255, 255, 255, 255), 'xb', larg=960, max_linhas=3)
    barra = acento + (255,)
    d.rounded_rectangle((W / 2 - 110, y + 14, W / 2 + 110, y + 30), 8, fill=barra)
    texto(d, hook[1], y + 70, 46, (253, 224, 120, 255), 'md', larg=960, max_linhas=2, sombra=False)
    texto(d, 'Fique até o final · Watch till the end', 1000 + lh + 60, 38, (255, 255, 255, 230), 'sb', larg=960, max_linhas=1)
    return im, ui

def logo_redondo(logo, diam):
    f = ImageOps.exif_transpose(logo).convert('RGBA')
    esc = (diam * 0.80) / max(f.width, f.height)
    f = f.resize((max(1, int(f.width * esc)), max(1, int(f.height * esc))), Image.LANCZOS)
    base = Image.new('RGBA', (diam + 40, diam + 40), (0, 0, 0, 0))
    sb = Image.new('RGBA', base.size, (0, 0, 0, 0))
    ImageDraw.Draw(sb).ellipse((20, 30, 20 + diam, 30 + diam), fill=(0, 0, 0, 150))
    base.alpha_composite(sb.filter(ImageFilter.GaussianBlur(14)))
    ImageDraw.Draw(base).ellipse((20, 20, 20 + diam, 20 + diam), fill=(255, 255, 255, 255))
    base.alpha_composite(f, (20 + (diam - f.width) // 2, 20 + (diam - f.height) // 2))
    return base

def quadro_fim(loja, whats, pt, en, acento, logo=None):
    im = fundo(None, acento).convert('RGBA')
    ui = Image.new('RGBA', (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(ui)
    topo(d, loja)
    if logo is not None:
        lg = logo_redondo(logo, 300); ui.alpha_composite(lg, ((W - lg.width) // 2, 220)); d = ImageDraw.Draw(ui)
    y = texto(d, 'Gostou?', 600, 140, (255, 255, 255, 255), 'xb', larg=960, max_linhas=1)
    y = texto(d, 'Chame agora no WhatsApp', y + 6, 62, (255, 255, 255, 255), 'xb', larg=960, max_linhas=2)
    texto(d, 'Message us now on WhatsApp', y + 8, 40, (253, 224, 120, 255), 'md', larg=960, max_linhas=1, sombra=False)
    pilula(d, whats or loja, 1090, 84, (255, 255, 255, 255), (15, 23, 42, 255), pad=56)
    texto(d, pt, 1370, 44, (255, 255, 255, 255), 'sb', larg=900, max_linhas=2, x0=90)
    texto(d, en, 1500, 36, (253, 224, 120, 255), 'md', larg=900, max_linhas=2, x0=90, sombra=False)
    return im, ui

VEF_COR = (109, 40, 217)

def qr_img(url, lado=440):
    import qrcode
    q = qrcode.QRCode(border=1, box_size=10, error_correction=qrcode.constants.ERROR_CORRECT_M)
    q.add_data(url); q.make(fit=True)
    return q.make_image(fill_color='black', back_color='white').convert('RGB').resize((lado, lado), Image.NEAREST)

def quadro_vef(url):
    im = fundo(None, VEF_COR).convert('RGBA')
    ui = Image.new('RGBA', (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(ui)
    pilula(d, 'VEF', 150, 96, (250, 204, 21, 255), (20, 20, 30, 255), pad=70)
    y = texto(d, 'Tenha a sua loja virtual', 400, 92, (255, 255, 255, 255), 'xb', larg=960, max_linhas=2)
    texto(d, 'Build your own online store', y + 6, 44, (253, 224, 120, 255), 'md', larg=960, max_linhas=1, sombra=False)
    itens = [('Vitrine online com seu catálogo', 'Online storefront'), ('Estoque, pedidos e clientes', 'Stock, orders and customers'), ('Vendedor com IA no WhatsApp', 'AI sales assistant on WhatsApp')]
    y = 800
    for pt, en in itens:
        d.ellipse((90, y + 14, 126, y + 50), fill=(250, 204, 21, 255))
        ft = fonte(42, 'sb'); d.text((150, y), pt, font=ft, fill=(255, 255, 255, 255))
        d.text((150, y + 52), en, font=fonte(30, 'md'), fill=(253, 224, 120, 255)); y += 118
    qr = qr_img(url, 420); pad = 26; bx = (W - (qr.width + pad * 2)) // 2; by = 1180
    d.rounded_rectangle((bx + 4, by + 10, bx + qr.width + pad * 2 + 4, by + qr.height + pad * 2 + 10), 40, fill=(0, 0, 0, 120))
    d.rounded_rectangle((bx, by, bx + qr.width + pad * 2, by + qr.height + pad * 2), 40, fill=(255, 255, 255, 255))
    ui.paste(qr, (bx + pad, by + pad))
    d = ImageDraw.Draw(ui)
    texto(d, 'Teste grátis por 3 meses', by + qr.height + pad * 2 + 22, 46, (250, 204, 21, 255), 'xb', larg=960, max_linhas=1)
    texto(d, 'Aponte a câmera  ·  Free 3-month trial, scan me', by + qr.height + pad * 2 + 90, 32, (255, 255, 255, 230), 'md', larg=960, max_linhas=1, sombra=False)
    return im, ui

async def _edge(txt, voz, arq):
    import edge_tts
    await asyncio.wait_for(edge_tts.Communicate(txt, voz, rate='+10%').save(arq), timeout=90)

def voz_para(txt, voz, arq):
    if TTS == 'kokoro':
        import soundfile as sf
        from kokoro_onnx import Kokoro
        k = Kokoro(os.environ['KOKORO_MODEL'], os.environ['KOKORO_VOICES'])
        a, sr = k.create(txt, voice='pf_dora', speed=1.0, lang='pt-br')
        sf.write(arq, a, sr)
    else:
        for tent in range(3):
            try:
                asyncio.run(_edge(txt, voz, arq)); break
            except Exception as e:
                if tent == 2: raise
                time.sleep(3)

def dur(arq):
    o = subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', arq])
    return float(o.decode().strip())

def sh(*a):
    r = subprocess.run(a, capture_output=True, text=True, timeout=600)
    if r.returncode: raise RuntimeError('ffmpeg: ' + r.stderr[-600:])

def cena(tmp, i, base, card, ui, txt_voz, voz, zoom=True):
    print(f'  cena {i}...', flush=True)
    """base: fundo RGB(A); card: PNG RGBA do cartão com a foto (ou None); ui: camada de textos/RGBA"""
    pb, pc, pu, aud, mp4 = f'{tmp}/b{i}.png', f'{tmp}/k{i}.png', f'{tmp}/u{i}.png', f'{tmp}/c{i}.mp3', f'{tmp}/c{i}.mp4'
    base.convert('RGB').save(pb); ui.save(pu)
    voz_para(txt_voz, voz, aud)
    d = dur(aud) + 0.55
    ent = ['-loop', '1', '-framerate', str(FPS), '-i', pb]
    if card is not None:
        card.save(pc)
        ent += ['-loop', '1', '-framerate', str(FPS), '-i', pc, '-loop', '1', '-framerate', str(FPS), '-i', pu, '-i', aud]
        fc = (f"[1:v]scale=w='trunc(iw*(1+0.05*t/{d:.2f})/2)*2':h='trunc(ih*(1+0.05*t/{d:.2f})/2)*2':eval=frame,format=rgba[k];"
              f"[0:v][k]overlay=x='(W-w)/2':y='(250+430)-h/2+0':format=auto,format=yuv420p[a];"
              f"[a][2:v]overlay=0:0:format=auto,fade=t=in:st=0:d=0.25,fade=t=out:st={d-0.2:.2f}:d=0.2,format=yuv420p[v];[3:a]apad=pad_dur=1,aresample=44100[a2]")
        mapa = ['-map', '[v]', '-map', '[a2]']
    else:
        ent += ['-loop', '1', '-framerate', str(FPS), '-i', pu, '-i', aud]
        fc = (f"[0:v][1:v]overlay=0:0:format=auto,zoompan=z='min(zoom+0.0005,1.05)':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={W}x{H}:fps={FPS},"
              f"fade=t=in:st=0:d=0.25,fade=t=out:st={d-0.2:.2f}:d=0.2,format=yuv420p[v];[2:a]apad=pad_dur=1,aresample=44100[a2]")
        mapa = ['-map', '[v]', '-map', '[a2]']
    sh('ffmpeg', '-y', '-loglevel', 'error', *ent, '-filter_complex', fc, *mapa, '-t', f'{d:.2f}', '-r', str(FPS),
       '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '128k', '-ar', '44100', '-ac', '2', mp4)
    return mp4, d

def http_get(url, **kw):
    """GET com 3 tentativas (o servidor às vezes recusa conexões da nuvem do GitHub)."""
    ult = None
    for t in range(kw.get('tent', 3)):
        try:
            r = requests.get(url, timeout=kw.get('timeout', 60)); r.raise_for_status(); return r
        except Exception as e:
            ult = e; time.sleep(3 * (t + 1))
    raise ult

def foto_do_roteiro(it):
    import base64
    b = it.get('foto_b64') or ''
    if not b: return None
    try: return Image.open(io.BytesIO(base64.b64decode(b)))
    except Exception: return None

def baixar_foto(url):
    """tenta o endereço normal e variações (http, www) quando o https é recusado"""
    alts = [url]
    for a, b in (('https://megabi.com.br', 'http://megabi.com.br'), ('https://megabi.com.br', 'https://www.megabi.com.br')):
        if url.startswith(a): alts.append(url.replace(a, b, 1))
    if url.startswith('https://megabi.com.br/'):   # último recurso: proxy público de imagens (busca a foto pelo servidor deles)
        alts.append('https://images.weserv.nl/?url=' + url[len('https://'):])
    ult = None
    for u in alts:
        try:
            r = http_get(u, timeout=(8, 30), tent=2); return Image.open(io.BytesIO(r.content))
        except Exception as e:
            ult = e
    print('  foto falhou', url[-40:], str(ult)[:80]); return None

def qr_url():
    return os.environ.get('VEF_QR_URL') or 'https://megabi.com.br/vef.html'

def montar(job, tmp):
    loja = job['loja']['nome']; voz = job['voz']
    acento = vivo(hex_rgb(job['loja'].get('cor', '')))
    from concurrent.futures import ThreadPoolExecutor
    urls = [it['foto'] for it in job['itens']]
    fotos = [foto_do_roteiro(it) for it in job['itens']]   # primeiro a foto embutida no roteiro; só baixa as que faltarem
    for rodada in range(3):
        falt = [i for i, f in enumerate(fotos) if f is None]
        if not falt: break
        with ThreadPoolExecutor(3) as ex: res = list(ex.map(baixar_foto, [urls[i] for i in falt]))
        for i, f in zip(falt, res): fotos[i] = f
        if any(f is None for f in fotos):
            print(f'  faltam {sum(f is None for f in fotos)} foto(s) (rodada {rodada + 1}/3); aguardando...', flush=True); time.sleep(30)
    if any(f is None for f in fotos): raise RuntimeError('nem todas as fotos baixaram; vídeo não gerado para não sair com quadro vazio (o robô tenta de novo na próxima hora)')
    boas = [f for f in fotos if f is not None]
    hook = HOOKS[time.localtime().tm_yday % len(HOOKS)]
    cenas = []
    im, ui = quadro_intro(loja, boas, acento, hook)
    cenas.append(cena(tmp, 0, im, None, ui, hook[0] + '. Fique até o final!', voz))
    tot = len(job['itens'])
    for k, (it, foto) in enumerate(zip(job['itens'], fotos), 1):
        bg = fundo(foto, acento)
        card = cartao(foto) if foto is not None else None
        ui = camada_item(loja, k, tot, it['nome'], it['preco_txt'], it['p'], it['e'], acento)
        falar = (it['p'].rstrip('.!? ') + '. ' if it['p'] else '') + f"{it['nome']}, por {it['preco_fala']}."
        cenas.append(cena(tmp, k, bg, card, ui, falar, voz))
    logo = None
    try:
        v = http_get(BASE + 'api.php?a=vitrine&loja=' + job['loja']['slug']).json()
        lp = (v.get('loja') or {}).get('logo') or ''
        if lp:
            logo = Image.open(io.BytesIO(http_get(BASE + lp.lstrip('/')).content))
    except Exception as e:
        print('  sem logo:', str(e)[:80])
    im, ui = quadro_fim(loja, job['loja']['whats'], job['outro']['p'], job['outro']['e'], acento, logo)
    cenas.append(cena(tmp, 98, im, None, ui, 'Gostou? ' + job['outro']['p'], voz))
    im, ui = quadro_vef(qr_url())
    cenas.append(cena(tmp, 99, im, None, ui, 'Quer uma loja virtual como esta? Conheça o V E F. Aponte a câmera e teste grátis por três meses.', voz))
    lista = f'{tmp}/lista.txt'
    open(lista, 'w').write(''.join(f"file '{c[0]}'\n" for c in cenas))
    total = sum(c[1] for c in cenas)
    solo = f'{tmp}/solo.mp4'
    sh('ffmpeg', '-y', '-loglevel', 'error', '-f', 'concat', '-safe', '0', '-i', lista, '-c', 'copy', solo)
    final = f'{tmp}/final.mp4'
    musica = f'{tmp}/musica.mp3'
    tem = False
    try:
        r = http_get(job['musica'])
        if r.status_code == 200 and len(r.content) > 10000:
            open(musica, 'wb').write(r.content); tem = True
    except Exception: pass
    if tem:
        sh('ffmpeg', '-y', '-loglevel', 'error', '-i', solo, '-stream_loop', '-1', '-i', musica,
           '-filter_complex', f'[1:a]volume=0.16,afade=t=in:d=1,afade=t=out:st={max(0,total-2.5):.2f}:d=2.5[m];[0:a][m]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[a]',
           '-map', '0:v', '-map', '[a]', '-c:v', 'copy', '-c:a', 'aac', '-b:a', '128k', '-movflags', '+faststart', '-t', f'{total:.2f}', final)
    else:
        sh('ffmpeg', '-y', '-loglevel', 'error', '-i', solo, '-c', 'copy', '-movflags', '+faststart', final)
    LIMITE = 59.0
    if total > LIMITE:
        f = total / (LIMITE - 0.5)
        rapido = f'{tmp}/rapido.mp4'
        sh('ffmpeg', '-y', '-loglevel', 'error', '-i', final, '-filter_complex', f'[0:v]setpts=PTS/{f:.4f}[v];[0:a]atempo={f:.4f}[a]',
           '-map', '[v]', '-map', '[a]', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23', '-pix_fmt', 'yuv420p', '-r', str(FPS),
           '-c:a', 'aac', '-b:a', '128k', '-movflags', '+faststart', rapido)
        final, total = rapido, total / f
        print(f'  acelerado {f:.2f}x para caber em {total:.0f}s (limite do status/reels cruzado)')
    return final, total

def publicar(arq, nome):
    """Publica o MP4 numa release do próprio repositório (público) e devolve o link direto.
    O VEF baixa dali: o envio direto da nuvem do GitHub para a Locaweb dava timeout."""
    repo = os.environ.get('GITHUB_REPOSITORY', 'megarf/vef-reels')
    tag = 'reels-latest'
    subprocess.run(['gh', 'release', 'create', tag, '--repo', repo, '--title', 'Reels do dia', '--notes', 'Vídeos gerados pelo robô.'], capture_output=True)
    import shutil
    dest = os.path.join(os.path.dirname(arq), nome)
    shutil.copy(arq, dest)
    sh('gh', 'release', 'upload', tag, dest, '--repo', repo, '--clobber')
    return f'https://github.com/{repo}/releases/download/{tag}/{nome}'

def main():
    j = api('lojas', teste='1' if TESTE else '', forcar='1' if FORCAR else '')
    lojas = [s for s in j['lojas'] if not SO_LOJA or s == SO_LOJA]
    print('Lojas:', lojas)
    erros = 0
    jobs = {}
    for slug in lojas:          # pede todos os roteiros agora, antes de baixar fotos (evita ficar sem conexão no meio)
        try: jobs[slug] = api('job', para=slug)['job']
        except Exception as e: erros += 1; print(f'  ERRO {slug} (roteiro): {e}')
    inicio = time.time()
    for slug in [x for x in lojas if x in jobs]:
        if time.time() - inicio > 40 * 60:   # não estourar o limite do job; a próxima hora refaz o que faltou
            erros += 1; print(f'  {slug}: adiado para a próxima execução (tempo esgotado)'); continue
        try:
            print(f'== {slug}')
            job = jobs[slug]
            with tempfile.TemporaryDirectory() as tmp:
                arq, total = montar(job, tmp)
                tam = os.path.getsize(arq)
                print(f'  vídeo pronto: {total:.0f}s, {tam/1e6:.1f} MB')
                if os.environ.get('SALVAR'):
                    os.makedirs(os.environ['SALVAR'], exist_ok=True)
                    import shutil; shutil.copy(arq, f"{os.environ['SALVAR']}/{slug}-{job['dia']}.mp4")
                nome = f"{slug}-{job['dia']}.mp4"
                url = publicar(arq, nome)
                print('  vídeo publicado:', url)
                if os.environ.get('SEM_ENVIO'):
                    print('  (sem WhatsApp)'); continue
                try:
                    api('entregar', _tent=2, para=slug, dia=job['dia'], teste='1' if TESTE else '', url=url)
                    print('  enviado ao responsável')
                except Exception as e:
                    print('  entrega direta falhou; o VEF busca o vídeo sozinho no GitHub:', str(e)[:100])
        except Exception as e:
            erros += 1; print(f'  ERRO {slug}: {e}')
            try: api('erro', _tent=1, para=slug, msg=str(e)[:200])
            except Exception: pass
    sys.exit(1 if erros else 0)

if __name__ == '__main__':
    main()
