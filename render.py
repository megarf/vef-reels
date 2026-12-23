#!/usr/bin/env python3
"""VEF Reels - robô de vídeo.
Busca no VEF a lista de lojas e o roteiro de cada uma, monta o vídeo vertical 1080x1920
(voz feminina pt-BR, legendas PT/EN e música) com ffmpeg e devolve o MP4 ao VEF, que envia ao responsável."""
import asyncio, io, json, os, subprocess, sys, tempfile, textwrap, time, urllib.parse
import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps

BASE = os.environ.get('VEF_URL', 'https://megabi.com.br/VEF/').rstrip('/') + '/'
KEY = os.environ['VEF_KEY']
SO_LOJA = os.environ.get('SO_LOJA', '').strip()
TESTE = os.environ.get('TESTE', '') == '1'
FORCAR = os.environ.get('FORCAR', '') == '1'
TTS = os.environ.get('TTS', 'edge')
W, H, FPS = 1080, 1920, 30
BG = (15, 23, 42)

def api(acao, **p):
    p.update({'a': 'wa_hook', 'loja': 'mega-tech', 'reels': acao, 'k': KEY})
    r = requests.get(BASE + 'api.php', params=p, timeout=120)
    try:
        j = r.json()
    except Exception:
        raise RuntimeError(f'VEF {acao}: resposta inválida ({r.status_code})')
    if not j.get('ok'):
        raise RuntimeError(f'VEF {acao}: {j.get("erro")}')
    return j

def fonte(tam, negrito=True):
    for f in (['/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf', '/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf'] if negrito else
              ['/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', '/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf']):
        if os.path.exists(f):
            return ImageFont.truetype(f, tam)
    return ImageFont.load_default()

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

def texto(d, txt, y, tam, cor, negrito=True, larg=1000, max_linhas=2, itálico=False):
    ft = fonte(tam, negrito)
    linhas = quebra(d, txt, ft, larg)
    while len(linhas) > max_linhas and tam > 26:
        tam -= 3; ft = fonte(tam, negrito); linhas = quebra(d, txt, ft, larg)
    for i, l in enumerate(linhas[:max_linhas]):
        w = d.textlength(l, font=ft)
        d.text(((W - w) / 2, y + i * int(tam * 1.25)), l, font=ft, fill=cor)
    return y + len(linhas[:max_linhas]) * int(tam * 1.25)

def quadro(loja, topo, foto, nome, preco, pt, en, centro=None):
    im = Image.new('RGB', (W, H), BG)
    d = ImageDraw.Draw(im)
    texto(d, loja, 80, 58, (255, 255, 255), larg=1000, max_linhas=1)
    texto(d, topo, 160, 38, (148, 163, 184), False, max_linhas=1)
    if foto is not None:
        f = ImageOps.exif_transpose(foto).convert('RGB')
        esc = min(960 / f.width, 930 / f.height)
        f = f.resize((max(1, int(f.width * esc)), max(1, int(f.height * esc))), Image.LANCZOS)
        im.paste(f, ((W - f.width) // 2, 250 + (930 - f.height) // 2))
    if centro:
        for (t, y, tam, cor, neg) in centro:
            texto(d, t, y, tam, cor, neg, max_linhas=2)
    if nome: texto(d, nome, 1255, 56, (255, 255, 255), True, max_linhas=1)
    if preco: texto(d, preco, 1345, 96, (250, 204, 21), True, max_linhas=1)
    if pt: texto(d, pt, 1500, 44, (255, 255, 255), True, max_linhas=2)
    if en: texto(d, en, 1650, 38, (253, 230, 138), False, max_linhas=2)
    return im

async def _edge(txt, voz, arq):
    import edge_tts
    await edge_tts.Communicate(txt, voz).save(arq)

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
    r = subprocess.run(a, capture_output=True, text=True)
    if r.returncode: raise RuntimeError('ffmpeg: ' + r.stderr[-600:])

def cena(tmp, i, img, txt_voz, voz):
    png, aud, mp4 = f'{tmp}/c{i}.png', f'{tmp}/c{i}.mp3', f'{tmp}/c{i}.mp4'
    img.save(png)
    voz_para(txt_voz, voz, aud)
    d = dur(aud) + 0.9
    n = int(d * FPS)
    sh('ffmpeg', '-y', '-loglevel', 'error', '-loop', '1', '-framerate', str(FPS), '-i', png, '-i', aud,
       '-filter_complex', f"[0:v]zoompan=z='min(zoom+0.0006,1.07)':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={W}x{H}:fps={FPS},format=yuv420p[v];[1:a]apad=pad_dur=1,aresample=44100[a]",
       '-map', '[v]', '-map', '[a]', '-t', f'{d:.2f}', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23', '-pix_fmt', 'yuv420p',
       '-c:a', 'aac', '-b:a', '128k', '-ar', '44100', '-ac', '2', mp4)
    return mp4, d

def montar(job, tmp):
    loja = job['loja']['nome']; voz = job['voz']
    cenas = []
    intro = quadro(loja, 'Os achados de hoje · Today\'s picks', None, None, None, job['intro']['p'], job['intro']['e'],
                   centro=[(loja, 640, 110, (250, 204, 21), True), ('Ofertas e novidades', 900, 64, (255, 255, 255), True), ('Deals and new arrivals', 1000, 46, (148, 163, 184), False)])
    cenas.append(cena(tmp, 0, intro, job['intro']['p'], voz))
    tot = len(job['itens'])
    for k, it in enumerate(job['itens'], 1):
        foto = None
        try:
            r = requests.get(it['foto'], timeout=60); foto = Image.open(io.BytesIO(r.content))
        except Exception as e:
            print('  foto falhou', it['foto'][-40:], e)
        q = quadro(loja, f'Achado {k} de {tot} · Pick {k} of {tot}', foto, it['nome'], it['preco_txt'], it['p'], it['e'])
        falar = (it['p'].rstrip('.!? ') + '. ' if it['p'] else '') + f"{it['nome']}, por {it['preco_fala']}."
        cenas.append(cena(tmp, k, q, falar, voz))
    fim = quadro(loja, 'Os achados de hoje · Today\'s picks', None, None, None, job['outro']['p'], job['outro']['e'],
                 centro=[('Chame no WhatsApp', 640, 76, (250, 204, 21), True), ('Message us on WhatsApp', 770, 46, (148, 163, 184), False), (job['loja']['whats'] or loja, 900, 80, (255, 255, 255), True)])
    cenas.append(cena(tmp, 99, fim, job['outro']['p'], voz))
    lista = f'{tmp}/lista.txt'
    open(lista, 'w').write(''.join(f"file '{c[0]}'\n" for c in cenas))
    total = sum(c[1] for c in cenas)
    solo = f'{tmp}/solo.mp4'
    sh('ffmpeg', '-y', '-loglevel', 'error', '-f', 'concat', '-safe', '0', '-i', lista, '-c', 'copy', solo)
    final = f'{tmp}/final.mp4'
    musica = f'{tmp}/musica.mp3'
    tem = False
    try:
        r = requests.get(job['musica'], timeout=60)
        if r.status_code == 200 and len(r.content) > 10000:
            open(musica, 'wb').write(r.content); tem = True
    except Exception: pass
    if tem:
        sh('ffmpeg', '-y', '-loglevel', 'error', '-i', solo, '-stream_loop', '-1', '-i', musica,
           '-filter_complex', f'[1:a]volume=0.16,afade=t=in:d=1,afade=t=out:st={max(0,total-2.5):.2f}:d=2.5[m];[0:a][m]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[a]',
           '-map', '0:v', '-map', '[a]', '-c:v', 'copy', '-c:a', 'aac', '-b:a', '128k', '-movflags', '+faststart', '-t', f'{total:.2f}', final)
    else:
        sh('ffmpeg', '-y', '-loglevel', 'error', '-i', solo, '-c', 'copy', '-movflags', '+faststart', final)
    return final, total

def main():
    j = api('lojas', teste='1' if TESTE else '', forcar='1' if FORCAR else '')
    lojas = [s for s in j['lojas'] if not SO_LOJA or s == SO_LOJA]
    print('Lojas:', lojas)
    erros = 0
    for slug in lojas:
        try:
            print(f'== {slug}')
            job = api('job', para=slug)['job']
            with tempfile.TemporaryDirectory() as tmp:
                arq, total = montar(job, tmp)
                tam = os.path.getsize(arq)
                print(f'  vídeo pronto: {total:.0f}s, {tam/1e6:.1f} MB')
                if os.environ.get('SALVAR'):
                    os.makedirs(os.environ['SALVAR'], exist_ok=True)
                    import shutil; shutil.copy(arq, f"{os.environ['SALVAR']}/{slug}-{job['dia']}.mp4")
                if os.environ.get('SEM_ENVIO'): continue
                nome = f"{slug}-{job['dia']}.mp4"
                with open(arq, 'rb') as f:
                    r = requests.post(BASE + 'api.php', params={'a': 'wa_hook', 'loja': 'mega-tech', 'reels': 'up', 'arq': nome, 'k': KEY},
                                      data=f.read(), headers={'Content-Type': 'application/octet-stream'}, timeout=300)
                if not r.json().get('ok'): raise RuntimeError('upload recusado: ' + r.text[:200])
                api('entregar', para=slug, dia=job['dia'], teste='1' if TESTE else '')
                print('  enviado ao responsável')
        except Exception as e:
            erros += 1; print(f'  ERRO {slug}: {e}')
            try: api('erro', para=slug, msg=str(e)[:200])
            except Exception: pass
    sys.exit(1 if erros else 0)

if __name__ == '__main__':
    main()
