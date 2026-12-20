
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

CONFIG_FILE = "config.json"

GUILD_ID = 1218702131650105465
GUILD = discord.Object(id=GUILD_ID)

CANAL_PANEL_ID = 1584271622762795171


# ==================================================
# CONFIGURACIÓN DE ROLES
# ==================================================

def cargar_configuracion():
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as archivo:
            datos = json.load(archivo)
            roles = datos.get("roles_autorizados", [])

            if not roles and datos.get("rol_autorizado"):
                roles = [datos["rol_autorizado"]]

            return {"roles_autorizados": roles}

    except (FileNotFoundError, json.JSONDecodeError):
        return {"roles_autorizados": []}


def guardar_configuracion(config):
    with open(CONFIG_FILE, "w", encoding="utf-8") as archivo:
        json.dump(config, archivo, ensure_ascii=False, indent=4)


config = cargar_configuracion()


# ==================================================
# CONEXIÓN CON GOOGLE SHEETS
# ==================================================

def llamar_google(accion, hash_empleado=None, empleado=None, usuario=None):

    datos = {
        "secret": GOOGLE_SCRIPT_SECRET,
        "accion": accion,
        "usuario": usuario or "Contratabot"
    }

    if hash_empleado:
        datos["hash"] = hash_empleado

    if empleado:
        datos["empleado"] = empleado

    contenido = json.dumps(datos).encode("utf-8")

    solicitud = urllib.request.Request(
        GOOGLE_SCRIPT_URL,
        data=contenido,
        headers={"Content-Type": "application/json"},
        method="POST"
    )

    with urllib.request.urlopen(solicitud, timeout=30) as respuesta:
        return json.loads(respuesta.read().decode("utf-8"))


async def ejecutar_google(*args, **kwargs):
    return await asyncio.to_thread(
        llamar_google, *args, **kwargs
    )


# ==================================================
# BOT
# ==================================================

intents = discord.Intents.default()

bot = commands.Bot(
    command_prefix="!",
    intents=intents
)


# ==================================================
# PERMISOS
# ==================================================

def tiene_permiso(interaction):

    if not interaction.guild:
        return False

    if not isinstance(interaction.user, discord.Member):
        return False

    if interaction.user.guild_permissions.administrator:
        return True

    roles_autorizados = config.get("roles_autorizados", [])

    return any(
        rol.id in roles_autorizados
        for rol in interaction.user.roles
    )


async def verificar_permiso(interaction):

    if not tiene_permiso(interaction):
        await interaction.response.send_message(
            "No tenés autorización para utilizar Contratabot.",
            ephemeral=True
        )
        return False

    return True


async def responder_google(
    interaction,
    accion,
    hash_empleado=None,
    empleado=None
):

    await interaction.response.defer(ephemeral=True)

    try:
        resultado = await ejecutar_google(
            accion,
            hash_empleado=hash_empleado,
            empleado=empleado,
            usuario=str(interaction.user)
        )

        return resultado

    except Exception as error:
        await interaction.followup.send(
            f"Error de conexión con Google Sheets: {error}",
            ephemeral=True
        )
        return None


# ==================================================
# CONFIGURAR ROLES
# ==================================================

class FormularioRoles(discord.ui.Modal):

    def __init__(self):
        super().__init__(title="Configurar roles autorizados")

        self.roles = discord.ui.TextInput(
            label="ID de los roles separados por comas",
            placeholder="123456789012345678, 987654321098765432",
            required=True,
            max_length=1000,
            style=discord.TextStyle.paragraph
        )

        self.add_item(self.roles)

    async def on_submit(self, interaction):

        if (
            not interaction.guild
            or not interaction.user.guild_permissions.administrator
        ):
            await interaction.response.send_message(
                "Solo un administrador puede configurar los roles.",
                ephemeral=True
            )
            return

        try:
            ids = list(dict.fromkeys(
                int(valor.strip())
                for valor in self.roles.value.split(",")
                if valor.strip()
            ))

            if not ids:
                raise ValueError

            roles_encontrados = []

            for rol_id in ids:
                rol = interaction.guild.get_role(rol_id)

                if rol is None:
                    await interaction.response.send_message(
                        f"No encontré el rol con ID `{rol_id}`.",
                        ephemeral=True
                    )
                    return

                roles_encontrados.append(rol)

            config["roles_autorizados"] = ids
            config.pop("rol_autorizado", None)

            guardar_configuracion(config)

            lista = "\n".join(
                f"• {rol.mention}"
                for rol in roles_encontrados
            )

            await interaction.response.send_message(
                "**Roles autorizados actualizados:**\n" + lista,
                ephemeral=True
            )

        except ValueError:
            await interaction.response.send_message(
                "Ingresá únicamente ID numéricos separados por comas.",
                ephemeral=True
            )


@bot.tree.command(
    name="configurar_rol",
    description="Configurar los roles autorizados."
)
async def configurar_rol(interaction: discord.Interaction):

    if (
        not interaction.guild
        or not interaction.user.guild_permissions.administrator
    ):
        await interaction.response.send_message(
            "Solo un administrador puede configurar los roles.",
            ephemeral=True
        )
        return

    await interaction.response.send_modal(FormularioRoles())


# ==================================================
# ALTA DE EMPLEADO - PRIMER FORMULARIO
# ==================================================

class AltaInicialModal(discord.ui.Modal):

    def __init__(self):
        super().__init__(title="Alta de empleado - Datos iniciales")

        self.hash = discord.ui.TextInput(
            label="Hash del empleado",
            required=True,
            max_length=100
        )

        self.nombre = discord.ui.TextInput(
            label="Nombre",
            required=True,
            max_length=60
        )

        self.apellido = discord.ui.TextInput(
            label="Apellido",
            required=True,
            max_length=60
        )

        self.telefono = discord.ui.TextInput(
            label="Teléfono",
            required=True,
            max_length=30
        )

        self.domicilio = discord.ui.TextInput(
            label="Domicilio",
            required=True,
            max_length=100
        )

        self.add_item(self.hash)
        self.add_item(self.nombre)
        self.add_item(self.apellido)
        self.add_item(self.telefono)
        self.add_item(self.domicilio)

    async def on_submit(self, interaction):

        if not await verificar_permiso(interaction):
            return

        datos = {
            "Hash": self.hash.value.strip(),
            "Nombre": self.nombre.value.strip(),
            "Apellido": self.apellido.value.strip(),
            "Teléfono": self.telefono.value.strip(),
            "Domicilio": self.domicilio.value.strip()
        }

        await interaction.response.send_message(
            "**Primer paso completado.**\n"
            "Ahora ingresá la nacionalidad para finalizar el alta.",
            view=CompletarAltaView(datos),
            ephemeral=True
        )


# ==================================================
# ALTA DE EMPLEADO - SEGUNDO FORMULARIO
# ==================================================

class NacionalidadModal(discord.ui.Modal):

    def __init__(self, datos):
        super().__init__(title="Finalizar alta de empleado")

        self.datos = datos

        self.nacionalidad = discord.ui.TextInput(
            label="Nacionalidad",
            required=True,
            max_length=60
        )

        self.add_item(self.nacionalidad)

    async def on_submit(self, interaction):

        if not await verificar_permiso(interaction):
            return

        self.datos["Nacionalidad"] = self.nacionalidad.value.strip()

        resultado = await responder_google(
            interaction,
            "alta",
            hash_empleado=self.datos["Hash"],
            empleado=self.datos
        )

        if resultado is None:
            return

        if resultado.get("ok"):
            mensaje = "Empleado registrado correctamente."
        else:
            mensaje = (
                "No se pudo completar el alta: "
                + str(resultado.get("error", "Error desconocido"))
            )

        await interaction.followup.send(
            mensaje,
            ephemeral=True
        )


class CompletarAltaView(discord.ui.View):

    def __init__(self, datos):
        super().__init__(timeout=300)
        self.datos = datos

    @discord.ui.button(
        label="Completar alta",
        emoji="📝",
        style=discord.ButtonStyle.success
    )
    async def completar(self, interaction, button):

        if not await verificar_permiso(interaction):
            return

        await interaction.response.send_modal(
            NacionalidadModal(self.datos)
        )


# ==================================================
# MODIFICAR EMPLEADO
# ==================================================

class ModificarHashModal(discord.ui.Modal):

    def __init__(self):
        super().__init__(title="Buscar empleado para modificar")

        self.hash = discord.ui.TextInput(
            label="Hash del empleado",
            required=True,
            max_length=100
        )

        self.add_item(self.hash)

    async def on_submit(self, interaction):

        if not await verificar_permiso(interaction):
            return

        await interaction.response.send_message(
            f"Hash del empleado: `{self.hash.value.strip()}`\n"
            "Presioná el botón para cargar los nuevos datos.",
            view=ModificarView(self.hash.value.strip()),
            ephemeral=True
        )


class ModificarView(discord.ui.View):

    def __init__(self, hash_empleado):
        super().__init__(timeout=300)
        self.hash_empleado = hash_empleado

    @discord.ui.button(
        label="Editar datos",
        emoji="✏️",
        style=discord.ButtonStyle.primary
    )
    async def editar(self, interaction, button):

        if not await verificar_permiso(interaction):
            return

        await interaction.response.send_modal(
            FormularioModificar(self.hash_empleado)
        )


class FormularioModificar(discord.ui.Modal):

    def __init__(self, hash_empleado):
        super().__init__(title="Modificar datos del empleado")

        self.hash_empleado = hash_empleado

        self.nombre = discord.ui.TextInput(
            label="Nombre",
            max_length=60
        )

        self.apellido = discord.ui.TextInput(
            label="Apellido",
            max_length=60
        )

        self.telefono = discord.ui.TextInput(
            label="Teléfono",
            max_length=30
        )

        self.domicilio = discord.ui.TextInput(
            label="Domicilio",
            max_length=100
        )

        self.nacionalidad = discord.ui.TextInput(
            label="Nacionalidad",
            max_length=60
        )

        self.add_item(self.nombre)
        self.add_item(self.apellido)
        self.add_item(self.telefono)
        self.add_item(self.domicilio)
        self.add_item(self.nacionalidad)

    async def on_submit(self, interaction):

        if not await verificar_permiso(interaction):
            return

        datos = {
            "Hash": self.hash_empleado,
            "Nombre": self.nombre.value.strip(),
            "Apellido": self.apellido.value.strip(),
            "Teléfono": self.telefono.value.strip(),
            "Domicilio": self.domicilio.value.strip(),
            "Nacionalidad": self.nacionalidad.value.strip()
        }

        resultado = await responder_google(
            interaction,
            "modificar",
            hash_empleado=self.hash_empleado,
            empleado=datos
        )

        if resultado is None:
            return

        if resultado.get("ok"):
            mensaje = "Datos del empleado modificados correctamente."
        else:
            mensaje = (
                "No se pudo modificar: "
                + str(resultado.get("error", "Error desconocido"))
            )

        await interaction.followup.send(
            mensaje,
            ephemeral=True
        )


# ==================================================
# CONSULTAR, BAJA Y REINCORPORAR
# ==================================================

class HashModal(discord.ui.Modal):

    def __init__(self, accion):

        titulos = {
            "consultar": "Consultar empleado",
            "baja": "Dar de baja",
            "reincorporar": "Reincorporar empleado"
        }

        super().__init__(title=titulos[accion])

        self.accion = accion

        self.hash = discord.ui.TextInput(
            label="Hash del empleado",
            required=True,
            max_length=100
        )

        self.add_item(self.hash)

    async def on_submit(self, interaction):

        if not await verificar_permiso(interaction):
            return

        hash_empleado = self.hash.value.strip()

        if self.accion == "consultar":

            resultado = await responder_google(
                interaction,
                "consultar",
                hash_empleado=hash_empleado
            )

            if resultado is None:
                return

            if not resultado.get("ok"):
                texto = str(
                    resultado.get("error", "Empleado no encontrado.")
                )
            else:
                datos = resultado.get("resultado", resultado)

                if isinstance(datos, dict):
                    texto = "\n".join(
                        f"**{clave}:** {valor}"
                        for clave, valor in datos.items()
                    )
                else:
                    texto = str(datos)

            await interaction.followup.send(
                f"**Resultado de la consulta:**\n{texto[:1800]}",
                ephemeral=True
            )

        else:

            accion_texto = (
                "dar de baja"
                if self.accion == "baja"
                else "reincorporar"
            )

            await interaction.response.send_message(
                f"¿Confirmás que querés {accion_texto} al empleado "
                f"con Hash `{hash_empleado}`?",
                view=ConfirmarOperacionView(
                    self.accion,
                    hash_empleado
                ),
                ephemeral=True
            )


# ==================================================
# CONFIRMAR BAJA O REINCORPORACIÓN
# ==================================================

class ConfirmarOperacionView(discord.ui.View):

    def __init__(self, accion, hash_empleado):
        super().__init__(timeout=120)

        self.accion = accion
        self.hash_empleado = hash_empleado

    @discord.ui.button(
        label="Confirmar",
        emoji="✅",
        style=discord.ButtonStyle.danger
    )
    async def confirmar(self, interaction, button):

        if not await verificar_permiso(interaction):
            return

        resultado = await responder_google(
            interaction,
            self.accion,
            hash_empleado=self.hash_empleado
        )

        if resultado is None:
            return

        if resultado.get("ok"):
            mensaje = (
                "Empleado dado de baja correctamente."
                if self.accion == "baja"
                else "Empleado reincorporado correctamente."
            )
        else:
            mensaje = (
                "No se pudo completar la operación: "
                + str(resultado.get("error", "Error desconocido"))
            )

        await interaction.followup.send(
            mensaje,
            ephemeral=True
        )

        self.stop()

    @discord.ui.button(
        label="Cancelar",
        emoji="❌",
        style=discord.ButtonStyle.secondary
    )
    async def cancelar(self, interaction, button):

        await interaction.response.edit_message(
            content="Operación cancelada.",
            view=None
        )

        self.stop()


# ==================================================
# LISTADO DE EMPLEADOS ACTIVOS
# ==================================================

async def mostrar_empleados(interaction):

    if not await verificar_permiso(interaction):
        return

    resultado = await responder_google(
        interaction,
        "listar"
    )

    if resultado is None:
        return

    if not resultado.get("ok"):
        await interaction.followup.send(
            f"Error: {resultado.get('error', 'Error desconocido')}",
            ephemeral=True
        )
        return

    empleados = resultado.get(
        "resultado",
        resultado.get("empleados", [])
    )

    if isinstance(empleados, dict):
        empleados = empleados.get("empleados", [])

    if not empleados:
        await interaction.followup.send(
            "No hay empleados activos registrados.",
            ephemeral=True
        )
        return

    lineas = [
        f"• **{e.get('Nombre', '')} {e.get('Apellido', '')}** "
        f"— Hash: `{e.get('Hash', '')}`"
        for e in empleados
    ]

    grupos = []
    actual = "**Empleados activos:**\n"

    for linea in lineas:

        if len(actual) + len(linea) + 1 > 1850:
            grupos.append(actual)
            actual = ""

        actual += linea + "\n"

    if actual:
        grupos.append(actual)

    for grupo in grupos:
        await interaction.followup.send(
            grupo,
            ephemeral=True
        )


# ==================================================
# PANEL PERMANENTE CON BOTONES
# ==================================================

class PanelView(discord.ui.View):

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Alta",
        emoji="🟢",
        style=discord.ButtonStyle.success,
        custom_id="kas_panel_alta"
    )
    async def alta(self, interaction, button):

        if not await verificar_permiso(interaction):
            return

        await interaction.response.send_modal(
            AltaInicialModal()
        )

    @discord.ui.button(
        label="Baja",
        emoji="🔴",
        style=discord.ButtonStyle.danger,
        custom_id="kas_panel_baja"
    )
    async def baja(self, interaction, button):

        if not await verificar_permiso(interaction):
            return

        await interaction.response.send_modal(
            HashModal("baja")
        )

    @discord.ui.button(
        label="Modificar",
        emoji="✏️",
        style=discord.ButtonStyle.primary,
        custom_id="kas_panel_modificar"
    )
    async def modificar(self, interaction, button):

        if not await verificar_permiso(interaction):
            return

        await interaction.response.send_modal(
            ModificarHashModal()
        )

    @discord.ui.button(
        label="Reincorporar",
        emoji="♻️",
        style=discord.ButtonStyle.success,
        custom_id="kas_panel_reincorporar"
    )
    async def reincorporar(self, interaction, button):

        if not await verificar_permiso(interaction):
            return

        await interaction.response.send_modal(
            HashModal("reincorporar")
        )

    @discord.ui.button(
        label="Consultar",
        emoji="🔎",
        style=discord.ButtonStyle.secondary,
        custom_id="kas_panel_consultar"
    )
    async def consultar(self, interaction, button):

        if not await verificar_permiso(interaction):
            return

        await interaction.response.send_modal(
            HashModal("consultar")
        )

    @discord.ui.button(
        label="Listado",
        emoji="📋",
        style=discord.ButtonStyle.secondary,
        custom_id="kas_panel_listado"
    )
    async def listado(self, interaction, button):

        await mostrar_empleados(interaction)


# ==================================================
# PUBLICAR PANEL
# ==================================================

@bot.tree.command(
    name="panel",
    description="Publicar el panel de gestión de empleados."
)
@app_commands.guilds(GUILD)
async def panel(interaction: discord.Interaction):

    if (
        not interaction.guild
        or not interaction.user.guild_permissions.administrator
    ):
        await interaction.response.send_message(
            "Solo un administrador puede publicar el panel.",
            ephemeral=True
        )
        return

    canal = interaction.guild.get_channel(CANAL_PANEL_ID)

    if canal is None:
        await interaction.response.send_message(
            "No encontré el canal configurado para el panel.",
            ephemeral=True
        )
        return

    embed = discord.Embed(
        title="🔧 KING AUTO SERVICE",
        description=(
            "**Panel de gestión de empleados**\n\n"
            "Seleccioná una de las siguientes operaciones "
            "para administrar el personal del taller.\n\n"
            "🟢 **Alta:** registrar un empleado nuevo.\n"
            "🔴 **Baja:** dar de baja a un empleado.\n"
            "✏️ **Modificar:** actualizar sus datos.\n"
            "♻️ **Reincorporar:** recuperar un empleado.\n"
            "🔎 **Consultar:** buscar un empleado por Hash.\n"
            "📋 **Listado:** ver los empleados activos.\n\n"
            "🔒 Las operaciones y los datos se muestran de forma privada."
        ),
        color=discord.Color.red()
    )

    embed.set_footer(
        text="King Auto Service | Contratabot"
    )

    try:
        await canal.send(
            embed=embed,
            view=PanelView()
        )

        await interaction.response.send_message(
            f"Panel publicado correctamente en {canal.mention}.",
            ephemeral=True
        )

    except discord.Forbidden:
        await interaction.response.send_message(
            "No tengo permisos para publicar en ese canal.",
            ephemeral=True
        )


# ==================================================
# INICIO Y SINCRONIZACIÓN
# ==================================================

@bot.event
async def on_ready():

    print(f"Contratabot conectado como {bot.user}")

    # Registrar botones persistentes cuando el bot ya está iniciado.
    # Se evita registrarlos nuevamente si Discord reconecta.
    if not getattr(bot, "panel_registrado", False):

        bot.add_view(PanelView())
        bot.panel_registrado = True

        print("Panel de empleados registrado correctamente.")

    try:

        bot.tree.copy_global_to(guild=GUILD)

        comandos = await bot.tree.sync(guild=GUILD)

        print(
            "Comandos sincronizados correctamente en King Auto Service: "
            f"{len(comandos)} comandos."
        )

    except Exception as error:

        print(f"Error al sincronizar comandos: {error}")


# ==================================================
# EJECUCIÓN
# ==================================================

if __name__ == "__main__":

    if not DISCORD_TOKEN:
        raise RuntimeError("Falta configurar DISCORD_TOKEN.")

    if not GOOGLE_SCRIPT_URL:
        raise RuntimeError("Falta configurar GOOGLE_SCRIPT_URL.")

    if not GOOGLE_SCRIPT_SECRET:
        raise RuntimeError("Falta configurar GOOGLE_SCRIPT_SECRET.")

    bot.run(DISCORD_TOKEN)
