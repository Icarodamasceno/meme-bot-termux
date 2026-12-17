# meme-bot-termux
Analisa vídeos de meme com o Gemini, valida, gera legenda e hashtags e posta Reels no Instagram (instagrapi). Feito para rodar no Termux.

Uso:
1. unzip meme-bot-termux.zip && cd meme-bot-termux
2. bash setup.sh
3. nano .env (chave do Gemini e login do Instagram)
4. Coloque vídeos .mp4 na pasta inbox/
5. python bot.py (com DRY_RUN=1 ele só simula)
6. Com tudo certo, mude DRY_RUN=0

Agendamento: crontab -e e adicione
0 12,19 * * * ~/meme-bot-termux/run.sh
Depois rode: crond

Aviso: o instagrapi é não oficial e viola os termos do Instagram. Use conta secundária para testar e poste com moderação.
