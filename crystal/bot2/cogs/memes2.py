import discord
from discord import app_commands
import discord
from discord import app_commands
from discord.ext import commands
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps
import asyncio
import io
from utils.http import sessao_http
import aiohttp
import re
import os
from utils.ban_decorator import not_banned
import textwrap

TELA_X = 385    # Posição horizontal (esquerda)
TELA_Y = -25     # Posição vertical (topo)
TELA_LARG = 630  # Largura que a imagem deve ter na tela
TELA_ALT = 630   # Altura que a imagem deve ter na tela


# --- Função Auxiliar para Obter Bytes da Imagem ---
def _liberar_moviepy():
    """Descarrega o moviepy da RAM depois de um render (ele é pesado)."""
    import gc, sys
    for nome in [n for n in sys.modules if n == "moviepy" or n.startswith("moviepy.")]:
        sys.modules.pop(nome, None)
    gc.collect()


_SEM_VIDEO = asyncio.Semaphore(1)  # só 1 render de vídeo por vez (RAM/CPU)


async def obter_bytes_imagem(ctx, member: discord.Member, url: str):
    """
    Tenta obter os bytes de uma imagem seguindo a prioridade:
    Anexo -> Membro Mencionado -> URL -> Autor do Comando
    """

    # 1. Verificar Anexos (Arquivos enviados do celular/PC)
    if ctx.message.attachments:
        attachment = ctx.message.attachments[0]
        # Verifica se é uma imagem suportada
        if any(attachment.filename.lower().endswith(ext) for ext in ['.png', '.jpg', '.jpeg', '.webp']):
            return await attachment.read()
        else:
            await ctx.send("⚠️ O arquivo anexado não parece ser uma imagem válida (png, jpg, webp).")
            return None

    # 2. Verificar se um membro foi mencionado
    if member:
        return await member.display_avatar.with_format("png").with_size(256).read()

    # 3. Verificar se uma URL foi fornecida
    if url:
        # Regex simples para validar se parece uma URL
        if not re.match(r'^https?://', url):
            await ctx.send("⚠️ A URL fornecida parece inválida. Certifique-se de que começa com http:// ou https://")
            return None

        async with sessao_http() as session:
            try:
                async with session.get(url) as response:
                    if response.status == 200:
                        content_type = response.headers.get('Content-Type', '')
                        if 'image' in content_type:
                            return await response.read()
                        else:
                            await ctx.send("⚠️ A URL fornecida não aponta para uma imagem válida.")
                            return None
                    else:
                        await ctx.send(f"⚠️ Não consegui baixar a imagem da URL. Erro: {response.status}")
                        return None
            except Exception as e:
                await ctx.send(f"⚠️ Ocorreu um erro ao acessar a URL: {e}")
                return None

    # 4. Padrão: Usar o avatar do autor do comando
    return await ctx.author.display_avatar.with_format("png").with_size(256).read()


# --- Meme "pedra": o rosto do cara vira a foto de perfil ---
PEDRA_BASE = "images/pedra.jpg"
PEDRA_CENTRO = (506, 454)      # centro da cabeça no meme
PEDRA_RAIOS = (168, 194)       # meia-largura / meia-altura da elipse
PEDRA_ANGULO = 18              # inclinação da cabeça (graus, horário)


def _montar_pedra(image_bytes: bytes) -> io.BytesIO:
    """Cola a imagem do usuário (elipse inclinada) sobre o rosto do meme. (síncrono — rode em thread)"""
    base = Image.open(PEDRA_BASE).convert("RGBA")
    W, H = base.size
    cx, cy = PEDRA_CENTRO
    rx, ry = PEDRA_RAIOS

    rosto = Image.open(io.BytesIO(image_bytes)).convert("RGBA")
    rosto = ImageOps.fit(rosto, (rx * 2, ry * 2), Image.LANCZOS)
    rosto = rosto.rotate(-PEDRA_ANGULO, expand=True, resample=Image.BICUBIC)

    # máscara elíptica (supersampling 2x + leve desfoque = borda suave)
    mascara = Image.new("L", (W * 2, H * 2), 0)
    ImageDraw.Draw(mascara).ellipse(((cx - rx) * 2, (cy - ry) * 2, (cx + rx) * 2, (cy + ry) * 2), fill=255)
    mascara = mascara.rotate(-PEDRA_ANGULO, center=(cx * 2, cy * 2)).resize((W, H), Image.LANCZOS)
    mascara = mascara.filter(ImageFilter.GaussianBlur(1.2))

    camada = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    camada.paste(rosto, (int(cx - rosto.width / 2), int(cy - rosto.height / 2)), rosto)
    base.paste(camada, (0, 0), mascara)

    buf = io.BytesIO()
    base.convert("RGB").save(buf, format="PNG")
    buf.seek(0)
    return buf


class Memes2(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.video_base_path = "images/surpreso.mp4"

    # --- Grupo de Comandos ---
    @commands.hybrid_group(
        name="memes2",
        description=" 「 Memes2 」A segunda categoria de memes do bot",
        aliases=["m2", "2memes"],
        invoke_without_command=True,
    )
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def memes2(self, ctx: commands.Context):
        embed = discord.Embed(
            title="2° Lista de memes:",
            description=(
                "/memes2 ata — Gere um meme da Mônica 'ATA'\n"
                "/memes2 akira — Gere um meme onde o Kaneda se assusta!\n"
                "/memes2 pedra — Coloque a sua cara no meme da pedra\n\n"
            ),
            color=discord.Color.blurple(),
        )
        embed.set_footer(text="2° Lista de memes, veja a primeira usando '/memes'")
        await ctx.reply(embed=embed, mention_author=False)

    # --- Comando ATA ---
    @memes2.command(
        name="ata",
        description="Gere um meme da Mônica 'ATA'",
        aliases=["monica"],
    )
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def comando_ata(self, ctx, member: discord.User = None, *, url: str = None):

        # Aviso visual de que o bot está processando
        async with ctx.typing():

            # 1. Obter os bytes da imagem baseada nas entradas opcionais
            image_bytes = await obter_bytes_imagem(ctx, member, url)

            if not image_bytes:
                # Se a função auxiliar retornou None, ela já enviou a mensagem de erro.
                return

            try:
                # 2. Processamento com Pillow
                def _montar_ata():
                    base_image = Image.open("images/ata-mônica.png").convert("RGBA")
                    input_image = Image.open(io.BytesIO(image_bytes)).convert("RGBA")
                    input_resized = input_image.resize((TELA_LARG, TELA_ALT), Image.Resampling.LANCZOS)
                    final_image = Image.new("RGBA", base_image.size, (0, 0, 0, 0))
                    final_image.paste(input_resized, (TELA_X, TELA_Y), input_resized)
                    final_image = Image.alpha_composite(final_image, base_image)
                    buf = io.BytesIO()
                    final_image.save(buf, format="PNG")
                    buf.seek(0)
                    return buf

                try:
                    output_buffer = await asyncio.to_thread(_montar_ata)
                except FileNotFoundError:
                    return await ctx.send("❌ Erro técnico: Arquivo base 'ata-monica.png' não encontrado no servidor.")

                # 4. Enviar
                file = discord.File(fp=output_buffer, filename="ata_meme.png")
                await ctx.reply(file=file, mention_author=False)

            except Exception as e:
                await ctx.send(f"❌ Ocorreu um erro interno ao processar a imagem: {e}")
                print(f"[ERRO] comando_ata: {e}")  # Para debug no console


    # --- Comando PEDRA ---
    @memes2.command(
        name="pedra",
        description="Coloque a sua cara (ou a de outro membro) no meme da pedra",
    )
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def comando_pedra(self, ctx, member: discord.User = None, *, url: str = None):
        async with ctx.typing():
            image_bytes = await obter_bytes_imagem(ctx, member, url)
            if not image_bytes:
                return
            if not os.path.exists(PEDRA_BASE):
                return await ctx.send("❌ Erro técnico: a imagem base 'pedra.jpg' não foi encontrada no servidor.")
            try:
                # Pillow roda numa thread: o bot continua respondendo enquanto a imagem é montada
                buf = await asyncio.to_thread(_montar_pedra, image_bytes)
                await ctx.reply(file=discord.File(buf, filename="pedra.png"), mention_author=False)
            except Exception as e:
                await ctx.send(f"❌ Ocorreu um erro interno ao processar a imagem: {e}")
                print(f"[ERRO] comando_pedra: {e}")


    @memes2.command(
        name="akira",
        description="Gere um meme onde o Kaneda se assusta!",
    )
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def comando_akira(self, ctx, member: discord.User = None, *, url: str = None):
        async with ctx.typing():
            # 1. Obter os bytes da imagem (avatar/anexo/url)
            image_bytes = await obter_bytes_imagem(ctx, member, url)
            
            if not image_bytes:
                return

            video_base_path = "images/kaneda.mp4"
            output_video_path = f"images/output_{ctx.author.id}.mp4"

            if not os.path.exists(video_base_path):
                return await ctx.send("❌ Erro técnico: O vídeo base não foi encontrado no servidor.")

            try:
                temp_image_path = f"images/temp_avatar_{ctx.author.id}.png"
                def _renderizar_akira():
                    from moviepy import VideoFileClip, ImageClip, CompositeVideoClip
                    # 2. Abrir e redimensionar a imagem com o Pillow para cobrir a tela inteira do flash
                    input_image = Image.open(io.BytesIO(image_bytes)).convert("RGBA")
                
                    # O vídeo original geralmente está em 512x512 ou 640x640. 
                    # Vamos ajustar a imagem do usuário para preencher o centro do flash
                    TELA_LARG, TELA_ALT = 470, 470
                    input_image = input_image.resize((TELA_LARG, TELA_ALT), Image.Resampling.LANCZOS)
                
                    temp_image_path = f"images/temp_avatar_{ctx.author.id}.png"
                    input_image.save(temp_image_path)

                    # 3. Processar o Vídeo com o MoviePy
                    video_clip = VideoFileClip(video_base_path)
                
                    # Criamos os clipes do avatar para aparecerem nos tempos exatos das telas pretas.
                    # Nota: Ajuste os segundos (ex: de 1.2s até 1.5s) conforme o ritmo exato do seu arquivo de vídeo.
                
                    # Atualizado para a sintaxe do MoviePy v2.0+ (.with_start, .with_duration e .with_position)
                    flash_1 = (ImageClip(temp_image_path)
                               .with_start(1.8)
                               .with_duration(0.5)
                               .with_position(('center', 'center'))) # Modificado aqui

                    flash_2 = (ImageClip(temp_image_path)
                               .with_start(4.0)
                               .with_duration(0.9)
                               .with_position(('center', 'center'))) # Modificado aqui

                    # Junta o vídeo base com os clipes que "piscam" na tela nos tempos configurados
                    video_final = CompositeVideoClip([video_clip, flash_1, flash_2])

                    # Renderiza o arquivo final mantendo o áudio original do susto
                    video_final.write_videofile(
                        output_video_path, 
                        codec="libx264", 
                        audio_codec="aac",
                        logger=None
                    )

                    # Fechar os arquivos para liberar a memória do sistema
                    video_clip.close()
                    flash_1.close()
                    flash_2.close()
                    video_final.close()

                async with _SEM_VIDEO:
                    await asyncio.get_running_loop().run_in_executor(None, _renderizar_akira)
                _liberar_moviepy()

                # 4. Enviar o vídeo renderizado ao Discord
                file = discord.File(fp=output_video_path, filename="meme_assustado.mp4")
                await ctx.reply(file=file)

                # Limpar os arquivos temporários criados no servidor
                if os.path.exists(temp_image_path): os.remove(temp_image_path)
                if os.path.exists(output_video_path): os.remove(output_video_path)

            except Exception as e:
                await ctx.send(f"❌ Ocorreu um erro interno ao processar o vídeo: {e}")
                if 'temp_image_path' in locals() and os.path.exists(temp_image_path): os.remove(temp_image_path)
                if 'output_video_path' in locals() and os.path.exists(output_video_path): os.remove(output_video_path)
                    
    def _gerar_imagem_texto(self, texto: str, largura_video: int) -> str:
        linhas = textwrap.wrap(texto, width=50)
        altura_barra = 50 + (len(linhas) * 35)
        
        # OBRIGATÓRIO: Garante que a altura da barra seja um número par
        if altura_barra % 2 != 0:
            altura_barra += 1

        img = Image.new('RGB', (largura_video, altura_barra), color='white')
        draw = ImageDraw.Draw(img)
        
        try:
            font = ImageFont.truetype("arial.ttf", 26)
        except OSError:
            font = ImageFont.load_default()

        y = 20
        for linha in linhas:
            bbox = draw.textbbox((0, 0), linha, font=font)
            w_texto = bbox[2] - bbox[0]
            x = (largura_video - w_texto) / 2
            draw.text((x, y), linha, fill='black', font=font)
            y += 35

        caminho_barra = f"temp_barra_{os.getpid()}.png"
        img.save(caminho_barra)
        return caminho_barra

    @memes2.command(name="surpreso", description="Gere um meme com o seu própio texto nele!")
    @not_banned()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def meme(self, ctx: commands.Context, *, texto: str):
        async with ctx.typing():
            caminho_out = f"meme_{ctx.message.id}.mp4"

            try:
                def _renderizar_surpreso():
                    from moviepy import VideoFileClip, ImageClip, clips_array
                    # 1. Carrega o vídeo original
                    clip_video = VideoFileClip(self.video_base_path)

                    # Garante que a largura do vídeo base também seja par
                    largura = clip_video.w if clip_video.w % 2 == 0 else clip_video.w - 1

                    # 2. Gera a barra superior
                    caminho_barra = self._gerar_imagem_texto(texto, largura)

                    # 3. Monta o clipe
                    clip_texto = ImageClip(caminho_barra).with_duration(clip_video.duration)
                    meme_final = clips_array([[clip_texto], [clip_video]])

                    # 4. Renderiza forçando o formato de pixels padrão (yuv420p) e o FPS original
                    meme_final.write_videofile(
                        caminho_out, 
                        codec='libx264', 
                        audio_codec='aac',
                        fps=clip_video.fps or 24,
                        ffmpeg_params=["-pix_fmt", "yuv420p"], # EVITA TELA PRETA NO DISCORD
                        logger=None
                    )
                    return clip_video, clip_texto, meme_final, caminho_barra

                async with _SEM_VIDEO:
                    clip_video, clip_texto, meme_final, caminho_barra = await asyncio.get_running_loop().run_in_executor(None, _renderizar_surpreso)

                # 5. Envia no canal
                file = discord.File(caminho_out, filename="meme.mp4")
                await ctx.send(file=file)

                # 6. Limpeza
                clip_video.close()
                clip_texto.close()
                meme_final.close()
                os.remove(caminho_barra)
                os.remove(caminho_out)
                _liberar_moviepy()

            except Exception as e:
                await ctx.send(f"⚠️ Ocorreu um erro ao gerar o meme: `{e}`")


async def setup(bot: commands.Bot):
    await bot.add_cog(Memes2(bot))
