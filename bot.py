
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


# ==================================================
# CONFIGURACIÓN DE ROLES
# ==================================================

def cargar_configuracion():
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as archivo:
            datos = json.load(archivo)

            roles = datos.get("roles_autorizados", [])

            # Compatibilidad con la configuración anterior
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

    if not interaction.guild or not isinstance(
        interaction.user, discord.Member
    ):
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


# ==================================================
# FORMULARIO DE EMPLEADOS
# ==================================================

class FormularioEmpleado(discord.ui.Modal):

    def __init__(self, accion, hash_empleado):

        super().__init__(title="Datos del empleado")

        self.accion = accion
        self.hash_empleado = hash_empleado

        self.nombre = discord.ui.TextInput(
            label="Nombre",
            placeholder="Ingresá el nombre",
            max_length=60
        )

        self.apellido = discord.ui.TextInput(
            label="Apellido",
            placeholder="Ingresá el apellido",
            max_length=60
        )

        self.telefono = discord.ui.TextInput(
            label="Teléfono",
            placeholder="Ingresá el teléfono",
            max_length=30
        )

        self.domicilio = discord.ui.TextInput(
            label="Domicilio",
            placeholder="Ingresá el domicilio",
            max_length=100
        )

        self.nacionalidad = discord.ui.TextInput(
            label="Nacionalidad",
            placeholder="Ingresá la nacionalidad",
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

        empleado = {
            "Hash": self.hash_empleado,
            "Nombre": self.nombre.value.strip(),
            "Apellido": self.apellido.value.strip(),
            "Teléfono": self.telefono.value.strip(),
            "Domicilio": self.domicilio.value.strip(),
            "Nacionalidad": self.nacionalidad.value.strip()
        }

        await interaction.response.defer(ephemeral=True)

        try:

            resultado = await ejecutar_google(
                self.accion,
                hash_empleado=self.hash_empleado,
                empleado=empleado,
                usuario=str(interaction.user)
            )

            if resultado.get("ok"):

                mensaje = (
                    "Empleado registrado correctamente."
                    if self.accion == "alta"
                    else "Datos del empleado modificados correctamente."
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

        except Exception as error:

            await interaction.followup.send(
                f"Error de conexión con Google Sheets: {error}",
                ephemeral=True
            )


# ==================================================
# FORMULARIO DE ROLES AUTORIZADOS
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

        if not interaction.guild or not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message(
                "Solo un administrador del servidor puede configurar los roles.",
                ephemeral=True
            )
            return

        try:

            ids = [
                int(valor.strip())
                for valor in self.roles.value.split(",")
                if valor.strip()
            ]

            ids = list(dict.fromkeys(ids))

            if not ids:
                raise ValueError

            roles_encontrados = []

            for rol_id in ids:

                rol = interaction.guild.get_role(rol_id)

                if rol is None:

                    await interaction.response.send_message(
                        f"No encontré el rol con ID `{rol_id}`. "
                        "Revisá los ID e intentá nuevamente.",
                        ephemeral=True
                    )
                    return

                roles_encontrados.append(rol)

            config["roles_autorizados"] = ids

            # Eliminar la configuración antigua
            config.pop("rol_autorizado", None)

            guardar_configuracion(config)

            lista = "\n".join(
                f"• {rol.mention}"
                for rol in roles_encontrados
            )

            await interaction.response.send_message(
                "**Roles autorizados actualizados correctamente:**\n"
                + lista,
                ephemeral=True
            )

        except ValueError:

            await interaction.response.send_message(
                "Ingresá únicamente ID numéricos separados por comas.",
                ephemeral=True
            )


# ==================================================
# COMANDO CONFIGURAR ROLES
# ==================================================

@bot.tree.command(
    name="configurar_rol",
    description="Configurar varios roles autorizados para Contratabot."
)
async def configurar_rol(interaction: discord.Interaction):

    if not interaction.guild or not interaction.user.guild_permissions.administrator:

        await interaction.response.send_message(
            "Solo un administrador puede configurar los roles.",
            ephemeral=True
        )
        return

    await interaction.response.send_modal(
        FormularioRoles()
    )


# ==================================================
# GRUPO DE COMANDOS DE EMPLEADOS
# ==================================================

empleado = app_commands.Group(
    name="empleado",
    description="Gestión de empleados de King Auto Service"
)


# ==================================================
# ALTA
# ==================================================

@empleado.command(
    name="alta",
    description="Registrar un empleado nuevo."
)
@app_commands.describe(
    hash_empleado="Hash único del empleado"
)
async def alta(
    interaction: discord.Interaction,
    hash_empleado: str
):

    if not await verificar_permiso(interaction):
        return

    await interaction.response.send_modal(
        FormularioEmpleado("alta", hash_empleado.strip())
    )


# ==================================================
# CONSULTAR
# ==================================================

@empleado.command(
    name="consultar",
    description="Consultar los datos de un empleado."
)
@app_commands.describe(
    hash_empleado="Hash único del empleado"
)
async def consultar(
    interaction: discord.Interaction,
    hash_empleado: str
):

    if not await verificar_permiso(interaction):
        return

    await interaction.response.defer(ephemeral=True)

    try:

        resultado = await ejecutar_google(
            "consultar",
            hash_empleado=hash_empleado,
            usuario=str(interaction.user)
        )

        texto = json.dumps(
            resultado,
            ensure_ascii=False,
            indent=2
        )

        await interaction.followup.send(
            f"**Consulta del empleado:**\n```json\n{texto[:1800]}\n```",
            ephemeral=True
        )

    except Exception as error:

        await interaction.followup.send(
            f"Error: {error}",
            ephemeral=True
        )


# ==================================================
# MODIFICAR
# ==================================================

@empleado.command(
    name="modificar",
    description="Modificar los datos de un empleado."
)
@app_commands.describe(
    hash_empleado="Hash único del empleado"
)
async def modificar(
    interaction: discord.Interaction,
    hash_empleado: str
):

    if not await verificar_permiso(interaction):
        return

    await interaction.response.send_modal(
        FormularioEmpleado("modificar", hash_empleado.strip())
    )


# ==================================================
# BAJA
# ==================================================

@empleado.command(
    name="baja",
    description="Dar de baja a un empleado."
)
@app_commands.describe(
    hash_empleado="Hash único del empleado"
)
async def baja(
    interaction: discord.Interaction,
    hash_empleado: str
):

    if not await verificar_permiso(interaction):
        return

    await interaction.response.defer(ephemeral=True)

    try:

        resultado = await ejecutar_google(
            "baja",
            hash_empleado=hash_empleado,
            usuario=str(interaction.user)
        )

        mensaje = (
            "Empleado dado de baja correctamente."
            if resultado.get("ok")
            else f"No se pudo realizar la baja: {resultado.get('error', 'Error desconocido')}"
        )

        await interaction.followup.send(
            mensaje,
            ephemeral=True
        )

    except Exception as error:

        await interaction.followup.send(
            f"Error: {error}",
            ephemeral=True
        )


# ==================================================
# REINCORPORAR
# ==================================================

@empleado.command(
    name="reincorporar",
    description="Reincorporar a un empleado dado de baja."
)
@app_commands.describe(
    hash_empleado="Hash único del empleado"
)
async def reincorporar(
    interaction: discord.Interaction,
    hash_empleado: str
):

    if not await verificar_permiso(interaction):
        return

    await interaction.response.defer(ephemeral=True)

    try:

        resultado = await ejecutar_google(
            "reincorporar",
            hash_empleado=hash_empleado,
            usuario=str(interaction.user)
        )

        mensaje = (
            "Empleado reincorporado correctamente."
            if resultado.get("ok")
            else f"No se pudo reincorporar: {resultado.get('error', 'Error desconocido')}"
        )

        await interaction.followup.send(
            mensaje,
            ephemeral=True
        )

    except Exception as error:

        await interaction.followup.send(
            f"Error: {error}",
            ephemeral=True
        )


# ==================================================
# LISTAR EMPLEADOS ACTIVOS
# ==================================================

@empleado.command(
    name="listar",
    description="Consultar el listado de empleados activos."
)
async def listar(interaction: discord.Interaction):

    if not await verificar_permiso(interaction):
        return

    await interaction.response.defer(ephemeral=True)

    try:

        resultado = await ejecutar_google(
            "listar",
            usuario=str(interaction.user)
        )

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

        texto = "\n".join(
            f"• **{e.get('Nombre', '')} {e.get('Apellido', '')}** "
            f"— Hash: `{e.get('Hash', '')}`"
            for e in empleados
        )

        await interaction.followup.send(
            f"**Empleados activos:**\n{texto[:1850]}",
            ephemeral=True
        )

    except Exception as error:

        await interaction.followup.send(
            f"Error: {error}",
            ephemeral=True
        )


# ==================================================
# REGISTRO DE COMANDOS
# ==================================================

bot.tree.add_command(empleado)


# ==================================================
# INICIO Y SINCRONIZACIÓN
# ==================================================

@bot.event
async def on_ready():

    print(f"Contratabot conectado como {bot.user}")

    try:

        # Copiar los comandos globales al servidor
        bot.tree.copy_global_to(guild=GUILD)

        # Sincronizar directamente en King Auto Service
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
