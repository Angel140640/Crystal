---
title: Diversão e Xadrez
description: Minijogos do /jogar e como jogar xadrez contra a Crystal ou contra amigos.
---

# 🎭 Diversão

Os minijogos ficam no grupo **`/jogar`**:

| Comando | O que é |
|---|---|
| `/jogar jogo-da-velha <oponente>` | Jogo da velha contra um amigo |
| `/jogar forca` | Forca contra o bot |
| `/jogar stop` | Stop/Adedonha contra o tempo |
| `/jogar adivinhacao` | Adivinhe o número secreto |
| `/jogar dado` | Dados de RPG (ex.: `2d6`) |
| `/jogar xadrez [oponente] [dificuldade] [cor]` | Xadrez ♟️ |

## ♟️ Xadrez

`/jogar xadrez` sem oponente → você joga **contra a Crystal**.
Com `oponente` → desafia outra pessoa, que precisa **aceitar o convite**
(2 minutos).

- **dificuldade** (só contra a Crystal): Fácil, Médio ou Difícil.
- **cor**: brancas, pretas ou aleatório. Em partida contra pessoa, quem
  desafia joga com a cor escolhida.

### Como jogar

O tabuleiro aparece como imagem. Na sua vez, clique em **♟ Fazer jogada** e
digite o lance:

- **Notação SAN:** `e4`, `Nf3`, `Bxc6`, `O-O` (roque curto), `O-O-O`
  (roque longo), `e8=Q` (promoção). Peças em inglês: N cavalo, B bispo,
  R torre, Q dama, K rei.
- **Notação UCI:** `e2e4`, `g1f3`. Promoção automática em dama quando você
  não informa a peça.

Outros botões:

| Botão | Função |
|---|---|
| 💡 Lances legais | Lista, só para você, todos os lances possíveis agora |
| 🤝 Empate | Oferece empate; o oponente aceita clicando no mesmo botão. A Crystal aceita se a posição estiver equilibrada |
| 🏳️ Desistir | Pede confirmação e encerra a partida |

O jogo termina por xeque-mate, afogamento, repetição, regra dos 50 lances,
material insuficiente, empate, desistência ou **10 minutos sem jogadas**.
Cada pessoa joga uma partida por vez. As partidas ficam só na memória do
bot: se ele reiniciar, a partida termina.
