
import os
import json
import asyncio
import urllib.request
import urllib.error

import discord
from discord import app_commands
from discord.ext import commands

# --------------------------------------------------
# CONFIGURACIÓN
# --------------------------------------------------

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
GOOGLE_SCRIPT_URL = os.getenv("GOOGLE_SCRIPT_URL")
GOOGLE_SCRIPT_SECRET = os.getenv("GOOGLE_SCRIPT_SECRET")

CONFIG_FILE = "config.json"


def cargar_configuracion():
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as archivo:
            return json.load(archivo)
    except (FileNotFoundError, json.JSONDecodeError):
        return {"rol_autorizado": None}


def guardar_configuracion(config):
    with open(CONFIG_FILE, "w", encoding="utf-8") as archivo:
        json.dump(config, archivo)


config = cargar_configuracion()


# --------------------------------------------------
# CONEXIÓN CON GOOGLE SHEETS
# --------------------------------------------------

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
    return await asyncio.to_thread(llamar_google, *args, **kwargs)


# --------------------------------------------------
# BOT Y PERMISOS
# --------------------------------------------------

intents = discord.Intents.default()

bot = commands.Bot(command_prefix="!", intents=intents)


def tiene_permiso(interaction: discord.Interaction):
    rol_id = config.get("rol_autorizado")

    if interaction.user.guild_permissions.administrator:
        return True

    if not rol_id:
        return False

    return any(rol.id == rol_id for rol in interaction.user.roles)


def comprobar_configuracion():
    return bool(DISCORD_TOKEN and GOOGLE_SCRIPT_URL and GOOGLE_SCRIPT_SECRET)


async def verificar_permiso(interaction):
    if not tiene_permiso(interaction):
        await interaction.response.send_message(
            "No tenés permiso para utilizar Contratabot.",
            ephemeral=True
        )
        return False

    return True


# --------------------------------------------------
# FORMULARIO DE EMPLEADO
# --------------------------------------------------

class FormularioEmpleado(discord.ui.Modal):

    def __init__(self, accion, hash_empleado=None, datos=None):
        super().__init__(title="Datos del empleado")

        self.accion = accion
        self.hash_empleado = hash_empleado
        datos = datos or {}

        self.nombre = discord.ui.TextInput(
            label="Nombre",
            default=datos.get("Nombre", ""),
            max_length=60
        )
        self.apellido = discord.ui.TextInput(
            label="Apellido",
            default=datos.get("Apellido", ""),
            max_length=60
        )
        self.telefono = discord.ui.TextInput(
            label="Teléfono",
            default=datos.get("Teléfono", ""),
            max_length=30
        )
        self.domicilio = discord.ui.TextInput(
            label="Domicilio",
            default=datos.get("Domicilio", ""),
            max_length=100
        )
        self.nacionalidad = discord.ui.TextInput(
            label="Nacionalidad",
            default=datos.get("Nacionalidad", ""),
            max_length=60
        )

        for campo in (
            self.nombre, self.apellido, self.telefono,
            self.domicilio, self.nacionalidad
        ):
            self.add_item(campo)

    async def on_submit(self, interaction: discord.Interaction):
        if not await verificar_permiso(interaction):
            return

        empleado = {
            "Hash": self.hash_empleado or "",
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
                await interaction.followup.send(
                    "Operación realizada correctamente.",
                    ephemeral=True
                )
            else:
                await interaction.followup.send(
                    f"No se pudo completar: {resultado.get('error', 'Error desconocido')}",
                    ephemeral=True
                )

        except Exception as error:
            await interaction.followup.send(
                f"Error de conexión: {error}",
                ephemeral=True
            )


# --------------------------------------------------
# COMANDOS
# --------------------------------------------------

@bot.tree.command(
    name="configurar_rol",
    description="Configura el rol autorizado para gestionar empleados."
)
@app_commands.describe(rol="Rol que podrá utilizar Contratabot")
async def configurar_rol(
    interaction: discord.Interaction,
    rol: discord.Role
):
    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message(
            "Solo un administrador puede configurar el rol.",
            ephemeral=True
        )
        return

    config["rol_autorizado"] = rol.id
    guardar_configuracion(config)

    await interaction.response.send_message(
        f"Rol autorizado configurado: {rol.mention}",
        ephemeral=True
    )


empleado = app_commands.Group(
    name="empleado",
    description="Gestión de empleados de King Auto Service"
)


@empleado.command(name="alta", description="Registrar un empleado nuevo.")
async def alta(interaction: discord.Interaction):
    if not await verificar_permiso(interaction):
        return

    await interaction.response.send_modal(
        FormularioEmpleado("alta")
    )


@empleado.command(name="consultar", description="Consultar un empleado.")
@app_commands.describe(hash_empleado="Hash único del empleado")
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

        await interaction.followup.send(
            f"Resultado:\n```json\n{json.dumps(resultado.get('resultado', resultado), ensure_ascii=False, indent=2)}\n```",
            ephemeral=True
        )

    except Exception as error:
        await interaction.followup.send(
            f"Error: {error}",
            ephemeral=True
        )


@empleado.command(name="modificar", description="Modificar los datos de un empleado.")
@app_commands.describe(hash_empleado="Hash único del empleado")
async def modificar(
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

        datos = resultado.get("resultado", {})

        if isinstance(datos, dict) and "empleado" in datos:
            datos = datos["empleado"]

        if not resultado.get("ok") or not isinstance(datos, dict):
            await interaction.followup.send(
                "No se encontró el empleado o no se pudieron recuperar sus datos.",
                ephemeral=True
            )
            return

        await interaction.followup.send(
            "Para modificar los datos, abrí el formulario:",
            ephemeral=True
        )
        await interaction.followup.send_modal(
            FormularioEmpleado("modificar", hash_empleado, datos)
        )

    except Exception as error:
        await interaction.followup.send(
            f"Error: {error}",
            ephemeral=True
        )


@empleado.command(name="baja", description="Dar de baja a un empleado.")
@app_commands.describe(hash_empleado="Hash único del empleado")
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

        await interaction.followup.send(
            "Baja realizada correctamente." if resultado.get("ok")
            else f"No se pudo realizar la baja: {resultado.get('error')}",
            ephemeral=True
        )

    except Exception as error:
        await interaction.followup.send(
            f"Error: {error}",
            ephemeral=True
        )


@empleado.command(name="reincorporar", description="Reincorporar a un empleado.")
@app_commands.describe(hash_empleado="Hash único del empleado")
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

        await interaction.followup.send(
            "Empleado reincorporado correctamente."
            if resultado.get("ok")
            else f"No se pudo reincorporar: {resultado.get('error')}",
            ephemeral=True
        )

    except Exception as error:
        await interaction.followup.send(
            f"Error: {error}",
            ephemeral=True
        )


@empleado.command(name="listar", description="Ver los empleados activos.")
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
                f"Error: {resultado.get('error')}",
                ephemeral=True
            )
            return

        empleados = resultado.get("resultado", [])

        if isinstance(empleados, dict):
            empleados = empleados.get("empleados", [])

        if not empleados:
            await interaction.followup.send(
                "No hay empleados activos registrados.",
                ephemeral=True
            )
            return

        texto = "\n".join(
            f"**{e.get('Nombre', '')} {e.get('Apellido', '')}** — Hash: `{e.get('Hash', '')}`"
            for e in empleados
        )

        await interaction.followup.send(
            texto[:1900],
            ephemeral=True
        )

    except Exception as error:
        await interaction.followup.send(
            f"Error: {error}",
            ephemeral=True
        )


bot.tree.add_command(empleado)


# --------------------------------------------------
# INICIO
# --------------------------------------------------

@bot.event
async def on_ready():
    print(f"Contratabot conectado como {bot.user}")

    try:
        await bot.tree.sync()
        print("Comandos sincronizados.")
    except Exception as error:
        print(f"Error al sincronizar comandos: {error}")


if __name__ == "__main__":
    if not comprobar_configuracion():
        raise RuntimeError(
            "Faltan las variables DISCORD_TOKEN, GOOGLE_SCRIPT_URL o GOOGLE_SCRIPT_SECRET."
        )

    bot.run(DISCORD_TOKEN)
