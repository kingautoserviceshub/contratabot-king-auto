
import os
import json
import asyncio
import urllib.request

import discord
from discord import app_commands
from discord.ext import commands


# ==================================================
# CONFIGURACIÓN
# ==================================================

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
GOOGLE_SCRIPT_URL = os.getenv("GOOGLE_SCRIPT_URL")
GOOGLE_SCRIPT_SECRET = os.getenv("GOOGLE_SCRIPT_SECRET")

GUILD_ID = 1218702131650105465
PANEL_CHANNEL_ID = 1584271622762795171

GUILD = discord.Object(id=GUILD_ID)

ARCHIVO_CONFIG = "config.json"

ROLES_AUTORIZADOS = []

TIEMPO_BORRADO = 120

TITULO_PANEL = "KING AUTO SERVICE | Gestión de empleados"


# ==================================================
# CONFIGURACIÓN DE ROLES
# ==================================================

def cargar_configuracion():

    global ROLES_AUTORIZADOS

    try:
        with open(ARCHIVO_CONFIG, "r", encoding="utf-8") as archivo:
            datos = json.load(archivo)

        ROLES_AUTORIZADOS = datos.get("roles_autorizados", [])

    except (FileNotFoundError, json.JSONDecodeError):
        ROLES_AUTORIZADOS = []


def guardar_configuracion():

    datos = {
        "roles_autorizados": ROLES_AUTORIZADOS
    }

    with open(ARCHIVO_CONFIG, "w", encoding="utf-8") as archivo:
        json.dump(datos, archivo, indent=4)


cargar_configuracion()


# ==================================================
# BOT
# ==================================================

intents = discord.Intents.default()

bot = commands.Bot(
    command_prefix="!",
    intents=intents
)


# ==================================================
# ELIMINACIÓN EXCLUSIVA DE RESPUESTAS PRIVADAS
# ==================================================

async def eliminar_mensaje_privado(mensaje):

    await asyncio.sleep(TIEMPO_BORRADO)

    try:

        await mensaje.delete()

        print("Respuesta privada eliminada correctamente.")

    except (discord.NotFound, discord.Forbidden):

        pass

    except discord.HTTPException as error:

        print(f"Error al eliminar mensaje privado: {error}")


async def enviar_respuesta_temporal(
    interaction,
    contenido=None,
    embed=None
):

    # Si la interacción todavía no fue respondida,
    # la reconocemos mediante una respuesta privada.

    if not interaction.response.is_done():

        await interaction.response.defer(ephemeral=True)

    # Enviamos un mensaje privado independiente.
    # No modificamos el mensaje original del panel.

    mensaje = await interaction.followup.send(
        content=contenido,
        embed=embed,
        ephemeral=True,
        wait=True
    )

    # El temporizador recibe únicamente el mensaje privado.

    asyncio.create_task(
        eliminar_mensaje_privado(mensaje)
    )


# ==================================================
# PERMISOS
# ==================================================

def tiene_permiso(interaction: discord.Interaction):

    if interaction.user.guild_permissions.administrator:
        return True

    roles_usuario = [
        rol.id for rol in getattr(interaction.user, "roles", [])
    ]

    return any(
        rol_id in ROLES_AUTORIZADOS
        for rol_id in roles_usuario
    )


async def verificar_permiso(interaction):

    if not tiene_permiso(interaction):

        await enviar_respuesta_temporal(
            interaction,
            "No tenés permisos para utilizar esta función."
        )

        return False

    return True


# ==================================================
# CONEXIÓN CON GOOGLE SHEETS
# ==================================================

def enviar_a_google(datos):

    if not GOOGLE_SCRIPT_URL or not GOOGLE_SCRIPT_SECRET:

        raise Exception(
            "Falta configurar la conexión con Google Sheets."
        )

    datos["secret"] = GOOGLE_SCRIPT_SECRET

    contenido = json.dumps(datos).encode("utf-8")

    solicitud = urllib.request.Request(
        GOOGLE_SCRIPT_URL,
        data=contenido,
        headers={
            "Content-Type": "application/json"
        },
        method="POST"
    )

    with urllib.request.urlopen(solicitud, timeout=30) as respuesta:

        resultado = json.loads(
            respuesta.read().decode("utf-8")
        )

    if not resultado.get("ok"):

        raise Exception(
            resultado.get("error", "Error desconocido de Google Sheets.")
        )

    return resultado.get("resultado")


async def ejecutar_google(datos):

    return await asyncio.to_thread(
        enviar_a_google,
        datos
    )


# ==================================================
# RESPUESTAS DE OPERACIONES
# ==================================================

async def responder_google(
    interaction,
    accion,
    hash_empleado="",
    empleado=None
):

    await interaction.response.defer(ephemeral=True)

    datos = {
        "accion": accion,
        "hash": hash_empleado,
        "usuario": str(interaction.user)
    }

    if empleado is not None:
        datos["empleado"] = empleado

    try:

        resultado = await ejecutar_google(datos)

        # CONSULTA DE UN EMPLEADO

        if isinstance(resultado, dict):

            embed = discord.Embed(
                title="Información del empleado",
                color=discord.Color.red()
            )

            for campo in [
                "Hash",
                "Nombre y apellido",
                "Teléfono",
                "Domicilio",
                "Fecha de baja"
            ]:

                valor = resultado.get(campo)

                if valor:

                    embed.add_field(
                        name=campo,
                        value=str(valor),
                        inline=False
                    )

            await enviar_respuesta_temporal(
                interaction,
                embed=embed
            )

        # LISTADO DE EMPLEADOS

        elif isinstance(resultado, list):

            if not resultado:

                await enviar_respuesta_temporal(
                    interaction,
                    "No hay empleados registrados."
                )

                return

            embed = discord.Embed(
                title="Listado de empleados activos",
                description=f"Total de empleados: {len(resultado)}",
                color=discord.Color.red()
            )

            for empleado_lista in resultado:

                nombre = empleado_lista.get(
                    "Nombre y apellido",
                    "Sin nombre"
                )

                hash_lista = empleado_lista.get(
                    "Hash",
                    "Sin Hash"
                )

                telefono = empleado_lista.get(
                    "Teléfono",
                    "Sin teléfono"
                )

                embed.add_field(
                    name=nombre,
                    value=(
                        f"**Hash:** {hash_lista}\n"
                        f"**Teléfono:** {telefono}"
                    ),
                    inline=False
                )

            await enviar_respuesta_temporal(
                interaction,
                embed=embed
            )

        # CONFIRMACIONES DE OPERACIONES

        else:

            await enviar_respuesta_temporal(
                interaction,
                str(resultado)
            )

    except Exception as error:

        await enviar_respuesta_temporal(
            interaction,
            f"No se pudo completar la operación.\n**Detalle:** {error}"
        )


# ==================================================
# MODAL: ALTA DE EMPLEADO
# ==================================================

class AltaModal(discord.ui.Modal, title="Registrar empleado"):

    hash_empleado = discord.ui.TextInput(
        label="Hash",
        placeholder="Ingresá el Hash del empleado",
        required=True,
        max_length=100
    )

    nombre = discord.ui.TextInput(
        label="Nombre y apellido",
        placeholder="Nombre completo",
        required=True,
        max_length=100
    )

    telefono = discord.ui.TextInput(
        label="Teléfono",
        placeholder="Número de teléfono",
        required=True,
        max_length=50
    )

    domicilio = discord.ui.TextInput(
        label="Domicilio",
        placeholder="Domicilio del empleado",
        required=True,
        max_length=150
    )

    async def on_submit(self, interaction):

        empleado = {
            "Hash": str(self.hash_empleado.value).strip(),
            "Nombre y apellido": str(self.nombre.value).strip(),
            "Teléfono": str(self.telefono.value).strip(),
            "Domicilio": str(self.domicilio.value).strip()
        }

        await responder_google(
            interaction,
            "alta",
            empleado["Hash"],
            empleado
        )


# ==================================================
# MODAL: CONSULTAR EMPLEADO
# ==================================================

class ConsultarModal(discord.ui.Modal, title="Consultar empleado"):

    hash_empleado = discord.ui.TextInput(
        label="Hash del empleado",
        placeholder="Ingresá el Hash",
        required=True,
        max_length=100
    )

    async def on_submit(self, interaction):

        await responder_google(
            interaction,
            "consultar",
            str(self.hash_empleado.value).strip()
        )


# ==================================================
# MODAL: MODIFICAR EMPLEADO
# ==================================================

class ModificarModal(discord.ui.Modal, title="Modificar empleado"):

    hash_empleado = discord.ui.TextInput(
        label="Hash del empleado",
        placeholder="Ingresá el Hash",
        required=True,
        max_length=100
    )

    nombre = discord.ui.TextInput(
        label="Nombre y apellido",
        placeholder="Nuevo nombre completo",
        required=True,
        max_length=100
    )

    telefono = discord.ui.TextInput(
        label="Teléfono",
        placeholder="Nuevo teléfono",
        required=True,
        max_length=50
    )

    domicilio = discord.ui.TextInput(
        label="Domicilio",
        placeholder="Nuevo domicilio",
        required=True,
        max_length=150
    )

    async def on_submit(self, interaction):

        empleado = {
            "Hash": str(self.hash_empleado.value).strip(),
            "Nombre y apellido": str(self.nombre.value).strip(),
            "Teléfono": str(self.telefono.value).strip(),
            "Domicilio": str(self.domicilio.value).strip()
        }

        await responder_google(
            interaction,
            "modificar",
            empleado["Hash"],
            empleado
        )


# ==================================================
# MODAL: DAR DE BAJA
# ==================================================

class BajaModal(discord.ui.Modal, title="Dar de baja"):

    hash_empleado = discord.ui.TextInput(
        label="Hash del empleado",
        placeholder="Ingresá el Hash",
        required=True,
        max_length=100
    )

    async def on_submit(self, interaction):

        await responder_google(
            interaction,
            "baja",
            str(self.hash_empleado.value).strip()
        )


# ==================================================
# MODAL: REINCORPORAR
# ==================================================

class ReincorporarModal(
    discord.ui.Modal,
    title="Reincorporar empleado"
):

    hash_empleado = discord.ui.TextInput(
        label="Hash del empleado",
        placeholder="Ingresá el Hash",
        required=True,
        max_length=100
    )

    async def on_submit(self, interaction):

        await responder_google(
            interaction,
            "reincorporar",
            str(self.hash_empleado.value).strip()
        )


# ==================================================
# PANEL PRINCIPAL
# ==================================================

class PanelView(discord.ui.View):

    def __init__(self):

        super().__init__(timeout=None)

    @discord.ui.button(
        label="Alta",
        emoji="➕",
        style=discord.ButtonStyle.success,
        custom_id="kas_panel_alta",
        row=0
    )
    async def alta(self, interaction, button):

        if not await verificar_permiso(interaction):
            return

        await interaction.response.send_modal(AltaModal())

    @discord.ui.button(
        label="Baja",
        emoji="➖",
        style=discord.ButtonStyle.danger,
        custom_id="kas_panel_baja",
        row=0
    )
    async def baja(self, interaction, button):

        if not await verificar_permiso(interaction):
            return

        await interaction.response.send_modal(BajaModal())

    @discord.ui.button(
        label="Modificar",
        emoji="✏️",
        style=discord.ButtonStyle.primary,
        custom_id="kas_panel_modificar",
        row=0
    )
    async def modificar(self, interaction, button):

        if not await verificar_permiso(interaction):
            return

        await interaction.response.send_modal(ModificarModal())

    @discord.ui.button(
        label="Reincorporar",
        emoji="🔄",
        style=discord.ButtonStyle.secondary,
        custom_id="kas_panel_reincorporar",
        row=1
    )
    async def reincorporar(self, interaction, button):

        if not await verificar_permiso(interaction):
            return

        await interaction.response.send_modal(ReincorporarModal())

    @discord.ui.button(
        label="Consultar",
        emoji="🔎",
        style=discord.ButtonStyle.primary,
        custom_id="kas_panel_consultar",
        row=1
    )
    async def consultar(self, interaction, button):

        if not await verificar_permiso(interaction):
            return

        await interaction.response.send_modal(ConsultarModal())

    @discord.ui.button(
        label="Listado",
        emoji="📋",
        style=discord.ButtonStyle.secondary,
        custom_id="kas_panel_listado",
        row=1
    )
    async def listado(self, interaction, button):

        if not await verificar_permiso(interaction):
            return

        await responder_google(
            interaction,
            "listar"
        )


# ==================================================
# MODAL: CONFIGURAR ROLES AUTORIZADOS
# ==================================================

class ConfigurarRolesModal(
    discord.ui.Modal,
    title="Configurar roles autorizados"
):

    roles = discord.ui.TextInput(
        label="IDs de roles",
        placeholder="Separá los IDs con comas",
        required=True,
        style=discord.TextStyle.paragraph,
        max_length=1000
    )

    async def on_submit(self, interaction):

        global ROLES_AUTORIZADOS

        try:

            nuevos_roles = [
                int(rol.strip())
                for rol in self.roles.value.split(",")
                if rol.strip()
            ]

            ROLES_AUTORIZADOS = list(set(nuevos_roles))

            guardar_configuracion()

            await enviar_respuesta_temporal(
                interaction,
                "Los roles autorizados fueron actualizados correctamente."
            )

        except ValueError:

            await enviar_respuesta_temporal(
                interaction,
                "Hay un ID inválido. Revisá que todos sean números."
            )


# ==================================================
# BUSCAR PANEL EXISTENTE
# ==================================================

async def buscar_panel_existente(canal):

    async for mensaje in canal.history(limit=100):

        if mensaje.author.id != bot.user.id:
            continue

        if not mensaje.embeds:
            continue

        if mensaje.embeds[0].title == TITULO_PANEL:
            return mensaje

    return None


# ==================================================
# COMANDO: PUBLICAR O RECUPERAR PANEL
# ==================================================

@bot.tree.command(
    name="panel",
    description="Publicar o recuperar el panel de gestión de empleados"
)
@app_commands.guilds(GUILD)
async def panel(interaction: discord.Interaction):

    if not interaction.user.guild_permissions.administrator:

        await enviar_respuesta_temporal(
            interaction,
            "Solo los administradores pueden publicar el panel."
        )

        return

    await interaction.response.defer(ephemeral=True)

    canal = bot.get_channel(PANEL_CHANNEL_ID)

    if canal is None:

        await enviar_respuesta_temporal(
            interaction,
            "No pude encontrar el canal de gestión de empleados."
        )

        return

    try:

        existente = await buscar_panel_existente(canal)

        if existente:

            await existente.edit(view=PanelView())

            mensaje = "El panel existente fue recuperado correctamente."

        else:

            embed = discord.Embed(
                title=TITULO_PANEL,
                description=(
                    "Utilizá los botones para administrar el personal del taller.\n\n"
                    "➕ **Alta:** registrar un nuevo empleado.\n"
                    "➖ **Baja:** dar de baja a un empleado.\n"
                    "✏️ **Modificar:** actualizar sus datos.\n"
                    "🔄 **Reincorporar:** reincorporar a un empleado.\n"
                    "🔎 **Consultar:** buscar un empleado por Hash.\n"
                    "📋 **Listado:** consultar los empleados activos."
                ),
                color=discord.Color.red()
            )

            embed.set_footer(
                text="King Auto Service | Contratabot"
            )

            # MENSAJE PERMANENTE DEL PANEL.
            # NO SE PROGRAMA SU ELIMINACIÓN.

            await canal.send(
                embed=embed,
                view=PanelView()
            )

            mensaje = "El panel fue publicado correctamente."

        await enviar_respuesta_temporal(
            interaction,
            mensaje
        )

    except discord.Forbidden:

        await enviar_respuesta_temporal(
            interaction,
            "No tengo permisos para leer el historial o publicar el panel."
        )

    except Exception as error:

        await enviar_respuesta_temporal(
            interaction,
            f"No se pudo recuperar el panel.\n**Detalle:** {error}"
        )


# ==================================================
# COMANDO: CONFIGURAR ROLES
# ==================================================

@bot.tree.command(
    name="configurar_rol",
    description="Configurar los roles autorizados para gestionar empleados"
)
@app_commands.guilds(GUILD)
async def configurar_rol(interaction: discord.Interaction):

    if not interaction.user.guild_permissions.administrator:

        await enviar_respuesta_temporal(
            interaction,
            "Solo los administradores pueden configurar los roles."
        )

        return

    await interaction.response.send_modal(
        ConfigurarRolesModal()
    )


# ==================================================
# INICIO DEL BOT
# ==================================================

@bot.event
async def on_ready():

    print(f"Contratabot conectado como {bot.user}")

    if not getattr(bot, "panel_registrado", False):

        bot.add_view(PanelView())

        bot.panel_registrado = True

        print("Panel permanente registrado correctamente.")

    try:

        bot.tree.copy_global_to(guild=GUILD)

        comandos = await bot.tree.sync(guild=GUILD)

        print(
            f"Comandos sincronizados: {len(comandos)}"
        )

    except Exception as error:

        print(
            f"Error al sincronizar comandos: {error}"
        )


# ==================================================
# EJECUTAR
# ==================================================

if not DISCORD_TOKEN:
    raise RuntimeError("Falta la variable DISCORD_TOKEN.")

bot.run(DISCORD_TOKEN)
