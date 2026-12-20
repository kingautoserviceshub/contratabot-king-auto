
import os
import json
import asyncio
import urllib.request
import urllib.error

import discord
from discord import app_commands
from discord.ext import commands


# =====================================================
# CONFIGURACIÓN
# =====================================================

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
GOOGLE_SCRIPT_URL = os.getenv("GOOGLE_SCRIPT_URL")
GOOGLE_SCRIPT_SECRET = os.getenv("GOOGLE_SCRIPT_SECRET")

GUILD_ID = 1218702131650105465
PANEL_CHANNEL_ID = 1584271622762795171

ARCHIVO_CONFIG = "config.json"

TIEMPO_BORRADO = 120  # 2 minutos

ROLES_AUTORIZADOS_INICIALES = [
    1218704309181481071,
    1218706015298519051,
    1223451488295190550
]


# =====================================================
# CONFIGURACIÓN DE ROLES
# =====================================================

def cargar_configuracion():

    if not os.path.exists(ARCHIVO_CONFIG):

        configuracion = {
            "roles_autorizados": ROLES_AUTORIZADOS_INICIALES
        }

        guardar_configuracion(configuracion)

        return configuracion

    try:

        with open(ARCHIVO_CONFIG, "r", encoding="utf-8") as archivo:
            configuracion = json.load(archivo)

        if "roles_autorizados" not in configuracion:
            configuracion["roles_autorizados"] = (
                ROLES_AUTORIZADOS_INICIALES
            )

        return configuracion

    except Exception as error:

        print(f"Error leyendo configuración: {error}")

        return {
            "roles_autorizados": ROLES_AUTORIZADOS_INICIALES
        }


def guardar_configuracion(configuracion):

    with open(ARCHIVO_CONFIG, "w", encoding="utf-8") as archivo:
        json.dump(configuracion, archivo, indent=4)


configuracion = cargar_configuracion()


# =====================================================
# BOT
# =====================================================

intents = discord.Intents.default()

bot = commands.Bot(
    command_prefix="!",
    intents=intents
)

GUILD = discord.Object(id=GUILD_ID)


# =====================================================
# PERMISOS
# =====================================================

def tiene_permiso(interaction):

    if interaction.guild is None:
        return False

    if interaction.user.guild_permissions.administrator:
        return True

    roles_usuario = [
        rol.id for rol in interaction.user.roles
    ]

    roles_autorizados = configuracion.get(
        "roles_autorizados", []
    )

    return any(
        rol in roles_autorizados
        for rol in roles_usuario
    )


# =====================================================
# BORRADO AUTOMÁTICO DE RESPUESTAS PRIVADAS
# =====================================================

async def borrar_respuesta_privada_despues(mensaje):

    await asyncio.sleep(TIEMPO_BORRADO)

    try:

        await mensaje.delete()

        print("Respuesta privada eliminada automáticamente.")

    except discord.NotFound:

        print("La respuesta privada ya no existe.")

    except discord.Forbidden:

        print("Discord no permitió eliminar la respuesta privada.")

    except discord.HTTPException as error:

        print(f"Error eliminando respuesta privada: {error}")


async def responder_privado(
    interaction,
    contenido=None,
    embed=None
):

    try:

        # Si todavía no respondió, diferimos la interacción.
        # Esto permite enviar después un mensaje privado independiente.

        if not interaction.response.is_done():

            await interaction.response.defer(
                ephemeral=True
            )

        # Enviamos un mensaje privado independiente.
        # wait=True permite obtener la referencia exacta del mensaje.

        mensaje = await interaction.followup.send(
            content=contenido,
            embed=embed,
            ephemeral=True,
            wait=True
        )

        # Programamos el borrado únicamente de ese mensaje privado.

        asyncio.create_task(
            borrar_respuesta_privada_despues(mensaje)
        )

    except discord.HTTPException as error:

        print(f"Error enviando respuesta privada: {error}")


# =====================================================
# CONEXIÓN CON GOOGLE SHEETS
# =====================================================

def enviar_a_google(datos):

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

    try:

        with urllib.request.urlopen(
            solicitud,
            timeout=30
        ) as respuesta:

            resultado = respuesta.read().decode("utf-8")

            return json.loads(resultado)

    except urllib.error.HTTPError as error:

        detalle = error.read().decode("utf-8")

        print(f"Error HTTP Google: {detalle}")

        return {
            "ok": False,
            "mensaje": "Error de comunicación con Google Sheets."
        }

    except Exception as error:

        print(f"Error Google Sheets: {error}")

        return {
            "ok": False,
            "mensaje": "No se pudo conectar con Google Sheets."
        }


async def ejecutar_google(datos):

    return await asyncio.to_thread(
        enviar_a_google,
        datos
    )


# =====================================================
# INTERPRETAR RESPUESTAS DE GOOGLE
# =====================================================

def obtener_mensaje(resultado):

    if not isinstance(resultado, dict):
        return str(resultado)

    if resultado.get("ok") is False:

        return resultado.get(
            "mensaje",
            resultado.get(
                "error",
                "Ocurrió un error."
            )
        )

    detalle = resultado.get("resultado")

    if isinstance(detalle, str):
        return detalle

    if isinstance(detalle, dict):

        lineas = ["**Información del empleado:**"]

        for campo, valor in detalle.items():

            if valor is not None and valor != "":

                lineas.append(
                    f"**{campo}:** {valor}"
                )

        mensaje = "\n".join(lineas)

        return mensaje[:1900]

    if isinstance(detalle, list):

        if not detalle:
            return "No hay empleados registrados."

        lineas = [
            "**Listado de empleados activos:**",
            ""
        ]

        for empleado in detalle:

            nombre = empleado.get(
                "Nombre y apellido",
                "Sin nombre"
            )

            hash_empleado = empleado.get(
                "Hash",
                "Sin Hash"
            )

            lineas.append(
                f"• **{nombre}** — Hash: `{hash_empleado}`"
            )

        mensaje = "\n".join(lineas)

        if len(mensaje) > 1900:
            mensaje = mensaje[:1850] + "\n\n... Listado abreviado."

        return mensaje

    return resultado.get(
        "mensaje",
        "Operación realizada correctamente."
    )


# =====================================================
# RESPONDER OPERACIONES DE GOOGLE
# =====================================================

async def responder_google(interaction, datos):

    try:

        if not interaction.response.is_done():

            await interaction.response.defer(
                ephemeral=True
            )

        resultado = await ejecutar_google(datos)

        mensaje = obtener_mensaje(resultado)

        if (
            isinstance(resultado, dict)
            and resultado.get("ok") is False
        ):

            await responder_privado(
                interaction,
                f"❌ {mensaje}"
            )

        else:

            await responder_privado(
                interaction,
                f"✅ {mensaje}"
            )

    except Exception as error:

        print(f"Error procesando operación: {error}")

        try:

            await responder_privado(
                interaction,
                "❌ No se pudo completar la operación. "
                "Revisá los registros de Railway."
            )

        except Exception as error_respuesta:

            print(
                f"Error enviando respuesta de operación: "
                f"{error_respuesta}"
            )


# =====================================================
# DIVIDIR NOMBRE Y APELLIDO
# =====================================================

def separar_nombre_completo(nombre_completo):

    partes = nombre_completo.strip().split()

    if len(partes) < 2:
        return None, None

    nombre = partes[0]

    apellido = " ".join(partes[1:])

    return nombre, apellido


# =====================================================
# MODAL: ALTA
# =====================================================

class AltaModal(discord.ui.Modal):

    def __init__(self):

        super().__init__(
            title="Registrar empleado"
        )

        self.hash = discord.ui.TextInput(
            label="Hash",
            placeholder="Ingrese el Hash del empleado",
            max_length=50
        )

        self.nombre = discord.ui.TextInput(
            label="Nombre y apellido",
            placeholder="Ingrese nombre y apellido",
            max_length=100
        )

        self.telefono = discord.ui.TextInput(
            label="Teléfono",
            placeholder="Ingrese el teléfono",
            max_length=30
        )

        self.domicilio = discord.ui.TextInput(
            label="Domicilio",
            placeholder="Ingrese el domicilio",
            max_length=150
        )

        self.add_item(self.hash)
        self.add_item(self.nombre)
        self.add_item(self.telefono)
        self.add_item(self.domicilio)

    async def on_submit(self, interaction):

        nombre, apellido = separar_nombre_completo(
            self.nombre.value
        )

        if not nombre:

            await responder_privado(
                interaction,
                "❌ Ingrese nombre y apellido."
            )

            return

        datos = {
            "action": "alta",
            "hash": self.hash.value.strip(),
            "nombre": nombre,
            "apellido": apellido,
            "telefono": self.telefono.value.strip(),
            "domicilio": self.domicilio.value.strip()
        }

        await responder_google(
            interaction,
            datos
        )


# =====================================================
# MODAL: BAJA
# =====================================================

class BajaModal(discord.ui.Modal):

    def __init__(self):

        super().__init__(
            title="Dar de baja empleado"
        )

        self.hash = discord.ui.TextInput(
            label="Hash del empleado",
            placeholder="Ingrese el Hash",
            max_length=50
        )

        self.add_item(self.hash)

    async def on_submit(self, interaction):

        datos = {
            "action": "baja",
            "hash": self.hash.value.strip()
        }

        await responder_google(
            interaction,
            datos
        )


# =====================================================
# MODAL: MODIFICAR
# =====================================================

class ModificarModal(discord.ui.Modal):

    def __init__(self):

        super().__init__(
            title="Modificar empleado"
        )

        self.hash = discord.ui.TextInput(
            label="Hash del empleado",
            placeholder="Ingrese el Hash",
            max_length=50
        )

        self.nombre = discord.ui.TextInput(
            label="Nombre y apellido",
            placeholder="Ingrese nombre y apellido",
            max_length=100
        )

        self.telefono = discord.ui.TextInput(
            label="Teléfono",
            placeholder="Ingrese el teléfono",
            max_length=30
        )

        self.domicilio = discord.ui.TextInput(
            label="Domicilio",
            placeholder="Ingrese el domicilio",
            max_length=150
        )

        self.add_item(self.hash)
        self.add_item(self.nombre)
        self.add_item(self.telefono)
        self.add_item(self.domicilio)

    async def on_submit(self, interaction):

        nombre, apellido = separar_nombre_completo(
            self.nombre.value
        )

        if not nombre:

            await responder_privado(
                interaction,
                "❌ Ingrese nombre y apellido."
            )

            return

        datos = {
            "action": "modificar",
            "hash": self.hash.value.strip(),
            "nombre": nombre,
            "apellido": apellido,
            "telefono": self.telefono.value.strip(),
            "domicilio": self.domicilio.value.strip()
        }

        await responder_google(
            interaction,
            datos
        )


# =====================================================
# MODAL: REINCORPORAR
# =====================================================

class ReincorporarModal(discord.ui.Modal):

    def __init__(self):

        super().__init__(
            title="Reincorporar empleado"
        )

        self.hash = discord.ui.TextInput(
            label="Hash del empleado",
            placeholder="Ingrese el Hash",
            max_length=50
        )

        self.add_item(self.hash)

    async def on_submit(self, interaction):

        datos = {
            "action": "reincorporar",
            "hash": self.hash.value.strip()
        }

        await responder_google(
            interaction,
            datos
        )


# =====================================================
# MODAL: CONSULTAR
# =====================================================

class ConsultarModal(discord.ui.Modal):

    def __init__(self):

        super().__init__(
            title="Consultar empleado"
        )

        self.hash = discord.ui.TextInput(
            label="Hash del empleado",
            placeholder="Ingrese el Hash",
            max_length=50
        )

        self.add_item(self.hash)

    async def on_submit(self, interaction):

        datos = {
            "action": "consultar",
            "hash": self.hash.value.strip()
        }

        await responder_google(
            interaction,
            datos
        )


# =====================================================
# PANEL PERMANENTE
# =====================================================

class PanelView(discord.ui.View):

    def __init__(self):

        super().__init__(timeout=None)

    # ALTA

    @discord.ui.button(
        label="ALTA",
        style=discord.ButtonStyle.success,
        emoji="➕",
        custom_id="kas_panel_alta"
    )

    async def alta(self, interaction, button):

        if not tiene_permiso(interaction):

            await responder_privado(
                interaction,
                "⛔ No tenés permisos para utilizar este panel."
            )

            return

        await interaction.response.send_modal(
            AltaModal()
        )

    # BAJA

    @discord.ui.button(
        label="BAJA",
        style=discord.ButtonStyle.danger,
        emoji="➖",
        custom_id="kas_panel_baja"
    )

    async def baja(self, interaction, button):

        if not tiene_permiso(interaction):

            await responder_privado(
                interaction,
                "⛔ No tenés permisos para utilizar este panel."
            )

            return

        await interaction.response.send_modal(
            BajaModal()
        )

    # MODIFICAR

    @discord.ui.button(
        label="MODIFICAR",
        style=discord.ButtonStyle.primary,
        emoji="✏️",
        custom_id="kas_panel_modificar"
    )

    async def modificar(self, interaction, button):

        if not tiene_permiso(interaction):

            await responder_privado(
                interaction,
                "⛔ No tenés permisos para utilizar este panel."
            )

            return

        await interaction.response.send_modal(
            ModificarModal()
        )

    # REINCORPORAR

    @discord.ui.button(
        label="REINCORPORAR",
        style=discord.ButtonStyle.success,
        emoji="🔄",
        custom_id="kas_panel_reincorporar"
    )

    async def reincorporar(self, interaction, button):

        if not tiene_permiso(interaction):

            await responder_privado(
                interaction,
                "⛔ No tenés permisos para utilizar este panel."
            )

            return

        await interaction.response.send_modal(
            ReincorporarModal()
        )

    # CONSULTAR

    @discord.ui.button(
        label="CONSULTAR",
        style=discord.ButtonStyle.secondary,
        emoji="🔎",
        custom_id="kas_panel_consultar"
    )

    async def consultar(self, interaction, button):

        if not tiene_permiso(interaction):

            await responder_privado(
                interaction,
                "⛔ No tenés permisos para utilizar este panel."
            )

            return

        await interaction.response.send_modal(
            ConsultarModal()
        )

    # LISTADO

    @discord.ui.button(
        label="LISTADO",
        style=discord.ButtonStyle.secondary,
        emoji="📋",
        custom_id="kas_panel_listado"
    )

    async def listado(self, interaction, button):

        if not tiene_permiso(interaction):

            await responder_privado(
                interaction,
                "⛔ No tenés permisos para utilizar este panel."
            )

            return

        datos = {
            "action": "listar"
        }

        await responder_google(
            interaction,
            datos
        )


# =====================================================
# COMANDO: PUBLICAR PANEL
# =====================================================

@bot.tree.command(
    name="panel",
    description="Publicar o actualizar el panel de empleados"
)

@app_commands.guilds(GUILD)

async def panel(interaction):

    if not tiene_permiso(interaction):

        await responder_privado(
            interaction,
            "⛔ No tenés permisos para utilizar este comando."
        )

        return

    await interaction.response.defer(
        ephemeral=True
    )

    canal = bot.get_channel(PANEL_CHANNEL_ID)

    if canal is None:

        try:

            canal = await bot.fetch_channel(
                PANEL_CHANNEL_ID
            )

        except Exception as error:

            print(f"Error buscando canal: {error}")

            await responder_privado(
                interaction,
                "❌ No pude encontrar el canal del panel."
            )

            return

    embed = discord.Embed(
        title="KING AUTO SERVICE",
        description=(
            "## Gestión de empleados\n\n"
            "Utilizá los botones para administrar "
            "los empleados del taller.\n\n"
            "➕ **Alta:** registrar un empleado nuevo.\n"
            "➖ **Baja:** dar de baja un empleado.\n"
            "✏️ **Modificar:** actualizar sus datos.\n"
            "🔄 **Reincorporar:** reincorporar un empleado.\n"
            "🔎 **Consultar:** consultar información.\n"
            "📋 **Listado:** consultar empleados activos."
        ),
        color=discord.Color.red()
    )

    embed.set_footer(
        text="King Auto Service | Administración"
    )

    try:

        mensaje_existente = None

        async for mensaje in canal.history(limit=100):

            if (
                mensaje.author == bot.user
                and mensaje.embeds
                and mensaje.embeds[0].title == "KING AUTO SERVICE"
            ):

                mensaje_existente = mensaje
                break

        if mensaje_existente:

            await mensaje_existente.edit(
                embed=embed,
                view=PanelView()
            )

            texto = "✅ El panel existente fue actualizado."

        else:

            await canal.send(
                embed=embed,
                view=PanelView()
            )

            texto = "✅ El panel fue publicado correctamente."

        await responder_privado(
            interaction,
            texto
        )

    except Exception as error:

        print(f"Error publicando panel: {error}")

        await responder_privado(
            interaction,
            "❌ No se pudo publicar el panel. "
            "Revisá los permisos del bot en el canal."
        )


# =====================================================
# COMANDO: CONFIGURAR ROLES
# =====================================================

class ConfigurarRolModal(discord.ui.Modal):

    def __init__(self):

        super().__init__(
            title="Configurar roles autorizados"
        )

        roles_actuales = configuracion.get(
            "roles_autorizados", []
        )

        self.roles = discord.ui.TextInput(
            label="IDs de roles autorizados",
            placeholder="Separá los IDs con comas",
            default=", ".join(
                str(rol) for rol in roles_actuales
            ),
            style=discord.TextStyle.paragraph,
            required=True
        )

        self.add_item(self.roles)

    async def on_submit(self, interaction):

        try:

            ids = [
                int(rol.strip())
                for rol in self.roles.value.split(",")
                if rol.strip()
            ]

            if not ids:
                raise ValueError("Debe existir al menos un rol.")

            configuracion["roles_autorizados"] = ids

            guardar_configuracion(configuracion)

            await responder_privado(
                interaction,
                "✅ Los roles autorizados fueron actualizados."
            )

        except ValueError:

            await responder_privado(
                interaction,
                "❌ Revisá los IDs. Deben ser números separados por comas."
            )


@bot.tree.command(
    name="configurar_rol",
    description="Configurar los roles autorizados"
)

@app_commands.guilds(GUILD)

async def configurar_rol(interaction):

    if not interaction.user.guild_permissions.administrator:

        await responder_privado(
            interaction,
            "⛔ Solo los administradores pueden configurar los roles."
        )

        return

    await interaction.response.send_modal(
        ConfigurarRolModal()
    )


# =====================================================
# INICIO DEL BOT
# =====================================================

@bot.event
async def on_ready():

    print(f"Contratabot conectado como {bot.user}")

    if not getattr(bot, "panel_registrado", False):

        bot.add_view(
            PanelView()
        )

        bot.panel_registrado = True

    try:

        bot.tree.copy_global_to(
            guild=GUILD
        )

        await bot.tree.sync(
            guild=GUILD
        )

        print("Comandos sincronizados correctamente.")

    except Exception as error:

        print(f"Error sincronizando comandos: {error}")


# =====================================================
# EJECUTAR
# =====================================================

if not DISCORD_TOKEN:
    raise RuntimeError("Falta la variable DISCORD_TOKEN.")

if not GOOGLE_SCRIPT_URL:
    raise RuntimeError("Falta la variable GOOGLE_SCRIPT_URL.")

if not GOOGLE_SCRIPT_SECRET:
    raise RuntimeError("Falta la variable GOOGLE_SCRIPT_SECRET.")

bot.run(DISCORD_TOKEN)
