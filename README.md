# VEF Reels

Robô que monta todo dia, às 12h (Brasília), o reels vertical (1080x1920) de cada loja ativa do VEF.

1. O VEF (PHP) escolhe os 5 produtos, evita os do dia anterior e escreve o roteiro.
2. Este robô gera a voz feminina (pt-BR, edge-tts), monta o vídeo com ffmpeg (legendas PT/EN e música) e devolve o MP4 ao VEF.
3. O VEF envia o vídeo, pelo WhatsApp, ao responsável de cada loja.

Segredo necessário (Settings > Secrets and variables > Actions): `VEF_KEY` (o painel Master mostra o valor no botão "Mostrar chave do robô de vídeo").
Teste manual: aba Actions > "Reels diário" > Run workflow.
