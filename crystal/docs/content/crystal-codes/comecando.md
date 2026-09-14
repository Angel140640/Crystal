---
title: "Crystal Codes — Começando"
description: "Como gerar seu token, escrever seu primeiro arquivo .cc e ligar a Crystal Codes no seu servidor."
---

# 🚀 Começando

Tudo o que envolve a Crystal Codes fica dentro do **Dashboard do seu
servidor**, no menu ☰ (o hambúrguer no topo da página), nas duas seções
novas: **🔑 Crystal Codes — Tokens** e **📁 Crystal Codes — Arquivos**.

## 1. Gere um token

Um token autoriza a execução de scripts `.cc` **naquele servidor
específico**. Ele não dá acesso a nenhum outro servidor, mesmo que você seja
admin em vários.

1. Abra o Dashboard do servidor → menu ☰ → **🔑 Crystal Codes — Tokens**.
2. Dê um nome pro token (ex: `producao`, `testes`) e clique em **Gerar
   token**.
3. Copie o valor mostrado — ele só aparece **uma vez**. Se perder, é só
   revogar e gerar outro.
4. Você pode ter até **5 tokens ativos** por servidor ao mesmo tempo (útil
   pra separar ambiente de teste do de produção, por exemplo).

> O token, por si só, não faz nada rodar. Ele só existe pra identificar
> "esse conjunto de arquivos pertence a este servidor". Quem efetivamente
> roda são os arquivos `.cc` que você sobe na aba de Arquivos — o toggle
> **ligado/desligado** é o que decide se eles executam ou não.

## 2. Escreva seu primeiro arquivo `.cc`

Um arquivo `.cc` guarda um ou mais [Módulos](/docs/crystal-codes/modulos).
Comece simples — repare que todo módulo precisa da linha `autorizacao: TOKEN`:

```cc
modulo "ola_mundo" {
    autorizacao: TOKEN
    descricao: "Meu primeiro Módulo"

    quando membro_entrou(membro) {
        enviar(canal: "#geral", texto: "Olá, {membro.mencao}! 👋")
    }
}
```

## 3. Suba o arquivo

Na aba **📁 Crystal Codes — Arquivos** você tem três formas de trabalhar:

- **Novo arquivo**: abre um editor de texto simples direto no navegador —
  escreva o código, clique em **Salvar arquivo**.
- **Upload .zip**: se você prefere escrever no seu editor local (VS Code,
  por exemplo), junte seus arquivos `.cc` num `.zip` e envie. Só arquivos
  terminados em `.cc` dentro do zip são importados; os demais são
  ignorados.
- **Baixar .zip**: a qualquer momento, baixe todos os arquivos `.cc` do
  servidor de volta, pra ter um backup local ou versionar no Git.

Cada servidor pode ter até **25 arquivos `.cc`** salvos, com até ~60KB cada
— de sobra pra dezenas de Módulos.

## 4. Ligue o motor

De volta na aba **🔑 Tokens**, ative o interruptor **"Execução da Crystal
Codes neste servidor"**. Sem isso ligado, nenhum arquivo roda — mesmo que
existam e estejam salvos, mesmo com token válido. É o freio de mão geral,
pra você poder desligar tudo rapidamente se algo se comportar de um jeito
inesperado, sem precisar apagar arquivo por arquivo.

## 5. Teste

Provoque o evento que você programou (nesse exemplo, entre com uma conta de
teste no servidor, ou peça pra alguém entrar) e veja a mensagem aparecer.
Se algo não funcionar, confira os **Logs de Moderação** do Dashboard — erros
de sintaxe ou de execução de scripts `.cc` aparecem lá, com o nome do
arquivo e a linha aproximada do problema.

## Próximo passo

Agora que o fluxo básico está claro, veja a
[sintaxe completa da linguagem](/docs/crystal-codes/sintaxe) pra aprender
variáveis, condicionais e laços.
