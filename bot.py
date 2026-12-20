import os
import json
import io
import re
import asyncio
import unicodedata
import urllib.request
import urllib.error

import discord
from discord import app_commands
from discord.ext import commands

# =====================================================
# CONFIGURACION
# =====================================================

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
GOOGLE_SCRIPT_URL = os.getenv("GOOGLE_SCRIPT_URL")
GOOGLE_SCRIPT_SECRET = os.getenv("GOOGLE_SCRIPT_SECRET")

GUILD_ID = 1218702131650105465
PANEL_CHANNEL_ID = 1584271622762795171
EMPLOYEES_CHANNEL_ID = 1505080375251042475

ARCHIVO_CONFIG = "config.json"
TIEMPO_BORRADO = 120

ROLES_AUTORIZADOS_INICIALES = [
    1218704309181481071,
    1218706015298519051,
    1223451488295190550
]

# El bot debe tener Message Content Intent habilitado tanto en el
# Developer Portal como aquí. Para hilos privados necesita acceso
# efectivo al hilo; Manage Threads permite enumerar hilos privados,
# pero Discord puede seguir denegando hilos a los que el bot no tenga acceso.

def cargar_configuracion():
    if not os.path.exists(ARCHIVO_CONFIG):
        config = {"roles_autorizados": ROLES_AUTORIZADOS_INICIALES}
        guardar_configuracion(config)
        return config
    try:
        with open(ARCHIVO_CONFIG, "r", encoding="utf-8") as f:
            config = json.load(f)
        config.setdefault("roles_autorizados", ROLES_AUTORIZADOS_INICIALES)
        return config
    except Exception as error:
        print(f"Error leyendo configuración: {error}")
        return {"roles_autorizados": ROLES_AUTORIZADOS_INICIALES}

def guardar_configuracion(config):
    with open(ARCHIVO_CONFIG, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=4)

configuracion = cargar_configuracion()

intents = discord.Intents.default()
intents.message_content = True

bot = commands.Bot(command_prefix="!", intents=intents)
GUILD = discord.Object(id=GUILD_ID)

def tiene_permiso(interaction):
    if interaction.guild is None:
        return False
    if interaction.user.guild_permissions.administrator:
        return True
    roles = [r.id for r in getattr(interaction.user, "roles", [])]
    permitidos = configuracion.get("roles_autorizados", [])
    return any(r in permitidos for r in roles)

async def borrar_respuesta_privada_despues(mensaje):
    await asyncio.sleep(TIEMPO_BORRADO)
    try:
        await mensaje.delete()
    except (discord.NotFound, discord.Forbidden, discord.HTTPException) as error:
        print(f"No se pudo borrar respuesta privada: {error}")

async def responder_privado(interaction, contenido=None, embed=None):
    try:
        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=True)
        mensaje = await interaction.followup.send(
            content=contenido, embed=embed, ephemeral=True, wait=True
        )
        asyncio.create_task(borrar_respuesta_privada_despues(mensaje))
    except discord.HTTPException as error:
        print(f"Error enviando respuesta privada: {error}")

# =====================================================
# GOOGLE SHEETS
# =====================================================

def enviar_a_google(datos):
    datos["secret"] = GOOGLE_SCRIPT_SECRET
    contenido = json.dumps(datos).encode("utf-8")
    solicitud = urllib.request.Request(
        GOOGLE_SCRIPT_URL,
        data=contenido,
        headers={"Content-Type": "application/json"},
        method="POST"
    )
    try:
        with urllib.request.urlopen(solicitud, timeout=60) as respuesta:
            return json.loads(respuesta.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detalle = error.read().decode("utf-8")
        print(f"Error HTTP Google: {detalle}")
        return {"ok": False, "mensaje": "Error de comunicación con Google Sheets."}
    except Exception as error:
        print(f"Error Google Sheets: {error}")
        return {"ok": False, "mensaje": "No se pudo conectar con Google Sheets."}

async def ejecutar_google(datos):
    return await asyncio.to_thread(enviar_a_google, datos)

def obtener_mensaje(resultado):
    if not isinstance(resultado, dict):
        return str(resultado)
    if resultado.get("ok") is False:
        return resultado.get("mensaje", resultado.get("error", "Ocurrió un error."))
    detalle = resultado.get("resultado")
    if isinstance(detalle, str):
        return detalle
    if isinstance(detalle, dict):
        lineas = ["**Información del empleado:**"]
        for campo, valor in detalle.items():
            if valor is not None and valor != "":
                lineas.append(f"**{campo}:** {valor}")
        return "\n".join(lineas)[:1900]
    if isinstance(detalle, list):
        if not detalle:
            return "No hay empleados registrados."
        lineas = ["**Listado de empleados activos:**", ""]
        for empleado in detalle:
            lineas.append(
                f"• **{empleado.get('Nombre y apellido', 'Sin nombre')}** "
                f"— Hash: `{empleado.get('Hash', 'Sin Hash')}`"
            )
        return "\n".join(lineas)[:1850]
    return resultado.get("mensaje", "Operación realizada correctamente.")

async def responder_google(interaction, datos):
    try:
        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=True)
        resultado = await ejecutar_google(datos)
        mensaje = obtener_mensaje(resultado)
        prefijo = "❌" if isinstance(resultado, dict) and resultado.get("ok") is False else "✅"
        await responder_privado(interaction, f"{prefijo} {mensaje}")
    except Exception as error:
        print(f"Error procesando operación: {error}")
        await responder_privado(
            interaction,
            "❌ No se pudo completar la operación. Revisá los registros de Railway."
        )

def separar_nombre_completo(nombre):
    partes = nombre.strip().split()
    if len(partes) < 2:
        return None, None
    return partes[0], " ".join(partes[1:])

# =====================================================
# LECTURA Y EXTRACCION DE DATOS DE HILOS
# =====================================================

def normalizar(texto):
    texto = unicodedata.normalize("NFKD", str(texto or ""))
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    texto = texto.casefold()
    texto = re.sub(r"[^a-z0-9]+", " ", texto)
    return " ".join(texto.split())

def extraer_candidatos_de_mensajes(mensajes):
    """Recolecta posibles teléfonos/domicilios para revisión humana. No guarda nada."""
    lineas = []
    for mensaje in mensajes:
        if mensaje.content:
            lineas.extend(mensaje.content.splitlines())
        for embed in mensaje.embeds:
            if embed.title:
                lineas.extend(embed.title.splitlines())
            if embed.description:
                lineas.extend(embed.description.splitlines())
            for campo in embed.fields:
                lineas.extend([f"{campo.name}: {campo.value}"])

    telefonos = []
    domicilios = []
    vistos_tel = set()
    vistos_dom = set()

    etiquetas_tel = re.compile(r"(?i)tel[eé]fono|celular|m[oó]vil|whatsapp|contacto")
    etiquetas_dom = re.compile(r"(?i)domicilio|direcci[oó]n|residencia|vivo en|vive en|ubicaci[oó]n")
    pistas_domicilio = re.compile(
        r"(?i)(calle|av\.?|avenida|pasaje|ruta|boulevard|bulevar|barrio|manzana|mz\.?|lote|n[°ºo]?\s*\d|esquina|entre calles|piso|depto|departamento)"
    )
    patron_numero = re.compile(r"(?<!\d)(?:\+?\d[\d\s().-]{6,}\d)(?!\d)")

    for linea in lineas:
        limpia = " ".join(str(linea).strip().split())
        if not limpia:
            continue
        # Los teléfonos se muestran como candidatos, incluso si aparecen sin etiqueta.
        for coincidencia in patron_numero.findall(limpia):
            digitos = re.sub(r"\D", "", coincidencia)
            if 8 <= len(digitos) <= 15:
                clave = digitos
                if clave not in vistos_tel:
                    vistos_tel.add(clave)
                    telefonos.append(limpia[:240])
                break
        # Direcciones rotuladas o líneas con indicios típicos de domicilio.
        if etiquetas_dom.search(limpia) or pistas_domicilio.search(limpia):
            clave = normalizar(limpia)
            if clave and clave not in vistos_dom:
                vistos_dom.add(clave)
                domicilios.append(limpia[:240])

    return {"telefonos": telefonos[:12], "domicilios": domicilios[:12]}

async def obtener_todos_los_hilos(canal):
    encontrados = {}
    # Hilos activos visibles para el bot.
    for hilo in getattr(canal, "threads", []):
        encontrados[hilo.id] = hilo

    # Hilos archivados públicos y privados. El endpoint de privados
    # requiere Manage Threads y el bot debe tener acceso permitido.
    for privado in (False, True):
        try:
            async for hilo in canal.archived_threads(
                limit=None, private=privado, joined=False
            ):
                encontrados[hilo.id] = hilo
        except discord.Forbidden:
            print(f"Sin permiso para enumerar hilos archivados (private={privado}).")
        except discord.HTTPException as error:
            print(f"Error enumerando hilos archivados: {error}")

    return list(encontrados.values())

async def leer_hilo(hilo):
    mensajes = []
    async for mensaje in hilo.history(limit=None, oldest_first=True):
        mensajes.append(mensaje)
    return extraer_candidatos_de_mensajes(mensajes)

async def actualizar_datos_empleados(interaction):
    if not tiene_permiso(interaction):
        await responder_privado(interaction, "⛔ No tenés permisos para utilizar este comando.")
        return

    await interaction.response.defer(ephemeral=True, thinking=True)

    try:
        canal = bot.get_channel(EMPLOYEES_CHANNEL_ID)
        if canal is None:
            canal = await bot.fetch_channel(EMPLOYEES_CHANNEL_ID)

        if not isinstance(canal, discord.TextChannel):
            await responder_privado(interaction, "❌ El ID configurado no corresponde a un canal de texto.")
            return

        # Solo consulta el listado de empleados. Esta versión NO modifica Google Sheets.
        resultado = await ejecutar_google({"action": "listar"})
        if not isinstance(resultado, dict) or resultado.get("ok") is False:
            await responder_privado(interaction, "❌ No pude obtener los empleados activos de Google Sheets.")
            return

        empleados = resultado.get("resultado", [])
        if not isinstance(empleados, list):
            await responder_privado(interaction, "❌ Google Sheets no devolvió un listado válido.")
            return

        hilos = await obtener_todos_los_hilos(canal)
        mapa_hilos = {}
        for hilo in hilos:
            mapa_hilos.setdefault(normalizar(hilo.name), []).append(hilo)

        sin_hilo, multiples, errores_acceso = [], [], []
        informe = [
            "INFORME DE REVISION DE CONTACTOS - KING AUTO SERVICE",
            "Modo seguro: este informe NO modificó Google Sheets.",
            "Los números y textos encontrados son candidatos; revisalos antes de cargarlos.",
            "=" * 68,
            ""
        ]
        procesados = 0
        con_candidatos = 0

        for empleado in empleados:
            nombre = str(empleado.get("Nombre y apellido", "")).strip()
            if not nombre:
                continue
            coincidencias = mapa_hilos.get(normalizar(nombre), [])
            if not coincidencias:
                sin_hilo.append(nombre)
                continue
            if len(coincidencias) > 1:
                multiples.append(nombre)
                continue

            hilo = coincidencias[0]
            try:
                datos = await leer_hilo(hilo)
                procesados += 1
            except (discord.Forbidden, discord.HTTPException) as error:
                print(f"No se pudo leer el hilo de {nombre}: {error}")
                errores_acceso.append(nombre)
                continue

            if datos["telefonos"] or datos["domicilios"]:
                con_candidatos += 1
            informe.append(f"EMPLEADO: {nombre}")
            informe.append(f"HILO: {hilo.name} (ID {hilo.id})")
            informe.append("Posibles teléfonos / líneas con números:")
            if datos["telefonos"]:
                informe.extend(f"  - {x}" for x in datos["telefonos"])
            else:
                informe.append("  - No se detectaron líneas con números de teléfono probables.")
            informe.append("Posibles domicilios / líneas relacionadas:")
            if datos["domicilios"]:
                informe.extend(f"  - {x}" for x in datos["domicilios"])
            else:
                informe.append("  - No se detectaron líneas con indicios de domicilio.")
            informe.extend(["-" * 68, ""])

        informe.append("RESUMEN")
        informe.append(f"Empleados activos consultados: {len(empleados)}")
        informe.append(f"Hilos encontrados y leídos: {procesados}")
        informe.append(f"Empleados con posibles datos para revisar: {con_candidatos}")
        if sin_hilo:
            informe.append("Sin hilo coincidente: " + ", ".join(sin_hilo))
        if multiples:
            informe.append("Hilos duplicados (revisión manual): " + ", ".join(multiples))
        if errores_acceso:
            informe.append("Sin acceso/error de lectura: " + ", ".join(errores_acceso))

        archivo = discord.File(
            io.BytesIO("\n".join(informe).encode("utf-8")),
            filename="revision_contactos_king_auto.txt"
        )
        resumen = (
            "📄 **Informe de revisión generado.**\n"
            f"Empleados activos: **{len(empleados)}**\n"
            f"Hilos leídos: **{procesados}**\n"
            f"Con posibles datos para revisar: **{con_candidatos}**\n"
            f"Sin hilo: **{len(sin_hilo)}** | Duplicados: **{len(multiples)}** | Errores de acceso: **{len(errores_acceso)}**\n\n"
            "Adjunto tenés un archivo con los candidatos agrupados por empleado. "
            "**No se guardó ni modificó ningún teléfono o domicilio en la planilla.**"
        )
        await interaction.followup.send(content=resumen, file=archivo, ephemeral=True)

    except discord.Forbidden:
        await responder_privado(
            interaction,
            "❌ No tengo acceso al canal o a algunos hilos privados. "
            "Comprobá permisos y que Contratabot sea miembro de esos hilos."
        )
    except Exception as error:
        print(f"Error en informe de datos: {error}")
        await responder_privado(interaction, "❌ Ocurrió un error. Revisá los registros de Railway.")

# =====================================================
# MODALES DE GESTION
# =====================================================

class AltaModal(discord.ui.Modal, title="Registrar empleado"):
    hash = discord.ui.TextInput(label="Hash", placeholder="Ingrese el Hash del empleado", max_length=50)
    nombre = discord.ui.TextInput(label="Nombre y apellido", placeholder="Ingrese nombre y apellido", max_length=100)
    telefono = discord.ui.TextInput(label="Teléfono", placeholder="Ingrese el teléfono", max_length=30)
    domicilio = discord.ui.TextInput(label="Domicilio", placeholder="Ingrese el domicilio", max_length=150)

    async def on_submit(self, interaction):
        nombre, apellido = separar_nombre_completo(self.nombre.value)
        if not nombre:
            await responder_privado(interaction, "❌ Ingrese nombre y apellido.")
            return
        await responder_google(interaction, {
            "action": "alta", "hash": self.hash.value.strip(),
            "nombre": nombre, "apellido": apellido,
            "telefono": self.telefono.value.strip(),
            "domicilio": self.domicilio.value.strip()
        })

class BajaModal(discord.ui.Modal, title="Dar de baja empleado"):
    hash = discord.ui.TextInput(label="Hash del empleado", placeholder="Ingrese el Hash", max_length=50)
    async def on_submit(self, interaction):
        await responder_google(interaction, {"action": "baja", "hash": self.hash.value.strip()})

class ModificarModal(discord.ui.Modal, title="Modificar empleado"):
    hash = discord.ui.TextInput(label="Hash del empleado", placeholder="Ingrese el Hash", max_length=50)
    nombre = discord.ui.TextInput(label="Nombre y apellido", placeholder="Ingrese nombre y apellido", max_length=100)
    telefono = discord.ui.TextInput(label="Teléfono", placeholder="Ingrese el teléfono", max_length=30)
    domicilio = discord.ui.TextInput(label="Domicilio", placeholder="Ingrese el domicilio", max_length=150)
    async def on_submit(self, interaction):
        nombre, apellido = separar_nombre_completo(self.nombre.value)
        if not nombre:
            await responder_privado(interaction, "❌ Ingrese nombre y apellido.")
            return
        await responder_google(interaction, {
            "action": "modificar", "hash": self.hash.value.strip(),
            "nombre": nombre, "apellido": apellido,
            "telefono": self.telefono.value.strip(),
            "domicilio": self.domicilio.value.strip()
        })

class ReincorporarModal(discord.ui.Modal, title="Reincorporar empleado"):
    hash = discord.ui.TextInput(label="Hash del empleado", placeholder="Ingrese el Hash", max_length=50)
    async def on_submit(self, interaction):
        await responder_google(interaction, {"action": "reincorporar", "hash": self.hash.value.strip()})

class ConsultarModal(discord.ui.Modal, title="Consultar empleado"):
    hash = discord.ui.TextInput(label="Hash del empleado", placeholder="Ingrese el Hash", max_length=50)
    async def on_submit(self, interaction):
        await responder_google(interaction, {"action": "consultar", "hash": self.hash.value.strip()})

class ConfigurarRolModal(discord.ui.Modal, title="Configurar roles autorizados"):
    roles = discord.ui.TextInput(
        label="IDs de roles autorizados",
        placeholder="Separá los IDs con comas",
        style=discord.TextStyle.paragraph,
        required=True
    )
    async def on_submit(self, interaction):
        try:
            ids = [int(x.strip()) for x in self.roles.value.split(",") if x.strip()]
            if not ids:
                raise ValueError()
            configuracion["roles_autorizados"] = ids
            guardar_configuracion(configuracion)
            await responder_privado(interaction, "✅ Los roles autorizados fueron actualizados.")
        except ValueError:
            await responder_privado(interaction, "❌ Revisá los IDs: deben ser números separados por comas.")

# =====================================================
# PANEL PERMANENTE
# =====================================================

class PanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    async def comprobar(self, interaction):
        if not tiene_permiso(interaction):
            await responder_privado(interaction, "⛔ No tenés permisos para utilizar este panel.")
            return False
        return True

    @discord.ui.button(label="ALTA", style=discord.ButtonStyle.success, emoji="➕", custom_id="kas_panel_alta")
    async def alta(self, interaction, button):
        if await self.comprobar(interaction):
            await interaction.response.send_modal(AltaModal())

    @discord.ui.button(label="BAJA", style=discord.ButtonStyle.danger, emoji="➖", custom_id="kas_panel_baja")
    async def baja(self, interaction, button):
        if await self.comprobar(interaction):
            await interaction.response.send_modal(BajaModal())

    @discord.ui.button(label="MODIFICAR", style=discord.ButtonStyle.primary, emoji="✏️", custom_id="kas_panel_modificar")
    async def modificar(self, interaction, button):
        if await self.comprobar(interaction):
            await interaction.response.send_modal(ModificarModal())

    @discord.ui.button(label="REINCORPORAR", style=discord.ButtonStyle.success, emoji="🔄", custom_id="kas_panel_reincorporar")
    async def reincorporar(self, interaction, button):
        if await self.comprobar(interaction):
            await interaction.response.send_modal(ReincorporarModal())

    @discord.ui.button(label="CONSULTAR", style=discord.ButtonStyle.secondary, emoji="🔎", custom_id="kas_panel_consultar")
    async def consultar(self, interaction, button):
        if await self.comprobar(interaction):
            await interaction.response.send_modal(ConsultarModal())

    @discord.ui.button(label="LISTADO", style=discord.ButtonStyle.secondary, emoji="📋", custom_id="kas_panel_listado")
    async def listado(self, interaction, button):
        if await self.comprobar(interaction):
            await responder_google(interaction, {"action": "listar"})

# =====================================================
# COMANDOS
# =====================================================

@bot.tree.command(name="panel", description="Publicar o actualizar el panel de empleados")
@app_commands.guilds(GUILD)
async def panel(interaction):
    if not tiene_permiso(interaction):
        await responder_privado(interaction, "⛔ No tenés permisos para utilizar este comando.")
        return
    await interaction.response.defer(ephemeral=True)
    canal = bot.get_channel(PANEL_CHANNEL_ID)
    if canal is None:
        try:
            canal = await bot.fetch_channel(PANEL_CHANNEL_ID)
        except Exception as error:
            print(f"Error buscando canal del panel: {error}")
            await responder_privado(interaction, "❌ No pude encontrar el canal del panel.")
            return

    embed = discord.Embed(
        title="KING AUTO SERVICE",
        description=(
            "## Gestión de empleados\n\n"
            "Utilizá los botones para administrar los empleados del taller.\n\n"
            "➕ **Alta:** registrar un empleado nuevo.\n"
            "➖ **Baja:** dar de baja un empleado.\n"
            "✏️ **Modificar:** actualizar sus datos.\n"
            "🔄 **Reincorporar:** reincorporar un empleado.\n"
            "🔎 **Consultar:** consultar información.\n"
            "📋 **Listado:** consultar empleados activos."
        ),
        color=discord.Color.red()
    )
    embed.set_footer(text="King Auto Service | Administración")
    try:
        existente = None
        async for mensaje in canal.history(limit=100):
            if mensaje.author == bot.user and mensaje.embeds and mensaje.embeds[0].title == "KING AUTO SERVICE":
                existente = mensaje
                break
        if existente:
            await existente.edit(embed=embed, view=PanelView())
            texto = "✅ El panel existente fue actualizado."
        else:
            await canal.send(embed=embed, view=PanelView())
            texto = "✅ El panel fue publicado correctamente."
        await responder_privado(interaction, texto)
    except Exception as error:
        print(f"Error publicando panel: {error}")
        await responder_privado(interaction, "❌ No se pudo publicar el panel. Revisá los permisos.")

@bot.tree.command(name="configurar_rol", description="Configurar los roles autorizados")
@app_commands.guilds(GUILD)
async def configurar_rol(interaction):
    if not interaction.user.guild_permissions.administrator:
        await responder_privado(interaction, "⛔ Solo los administradores pueden configurar los roles.")
        return
    modal = ConfigurarRolModal()
    modal.roles.default = ", ".join(str(x) for x in configuracion.get("roles_autorizados", []))
    await interaction.response.send_modal(modal)

@bot.tree.command(
    name="actualizar_datos_empleados",
    description="Completar teléfonos y domicilios desde los hilos privados de EMPLEADOS"
)
@app_commands.guilds(GUILD)
async def comando_actualizar_datos_empleados(interaction):
    await actualizar_datos_empleados(interaction)

# =====================================================
# INICIO
# =====================================================

@bot.event
async def on_ready():
    print(f"Contratabot conectado como {bot.user}")
    if not getattr(bot, "panel_registrado", False):
        bot.add_view(PanelView())
        bot.panel_registrado = True
    try:
        bot.tree.copy_global_to(guild=GUILD)
        await bot.tree.sync(guild=GUILD)
        print("Comandos sincronizados correctamente.")
    except Exception as error:
        print(f"Error sincronizando comandos: {error}")

if not DISCORD_TOKEN:
    raise RuntimeError("Falta la variable DISCORD_TOKEN.")
if not GOOGLE_SCRIPT_URL:
    raise RuntimeError("Falta la variable GOOGLE_SCRIPT_URL.")
if not GOOGLE_SCRIPT_SECRET:
    raise RuntimeError("Falta la variable GOOGLE_SCRIPT_SECRET.")

bot.run(DISCORD_TOKEN)
