import os
import json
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

# Imagen del encabezado del panel (debe estar junto a bot.py en Railway)
BANNER_FILENAME = "kas_banner.png"
BANNER_PATH = os.path.join(os.path.dirname(__file__), BANNER_FILENAME)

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

def extraer_campo(texto, etiquetas):
    # Solo captura datos explícitamente rotulados; evita adivinar.
    etiquetas_regex = "|".join(re.escape(x) for x in etiquetas)
    patron = re.compile(
        rf"(?im)^\s*(?:{etiquetas_regex})\s*[:：\-]\s*(.*?)\s*$"
    )
    coincidencias = patron.findall(texto or "")
    for valor in coincidencias:
        valor = valor.strip().strip("`*_ ")
        if valor and valor.lower() not in {"no tiene", "sin datos", "n/a", "na", "-"}:
            return valor[:150]
    return ""

def validar_telefono(valor):
    digitos = re.sub(r"\D", "", valor or "")
    return valor.strip() if 8 <= len(digitos) <= 15 else ""

def extraer_contacto_de_mensajes(mensajes):
    bloques = []
    for mensaje in mensajes:
        if mensaje.content:
            bloques.append(mensaje.content)
        for embed in mensaje.embeds:
            if embed.title:
                bloques.append(embed.title)
            if embed.description:
                bloques.append(embed.description)
            for campo in embed.fields:
                bloques.append(f"{campo.name}: {campo.value}")
    texto = "\n".join(bloques)
    telefono = extraer_campo(
        texto, ["teléfono", "telefono", "celular", "móvil", "movil", "número de teléfono", "numero de telefono"]
    )
    domicilio = extraer_campo(
        texto, ["domicilio", "dirección", "direccion", "residencia", "lugar de residencia"]
    )
    return {
        "telefono": validar_telefono(telefono),
        "domicilio": domicilio
    }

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
    return extraer_contacto_de_mensajes(mensajes)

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

        # Pide a Sheets el listado oficial de empleados activos.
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
            clave = normalizar(hilo.name)
            mapa_hilos.setdefault(clave, []).append(hilo)

        contactos = []
        sin_hilo = []
        multiples = []
        sin_datos = []
        errores_acceso = []

        for empleado in empleados:
            nombre = str(empleado.get("Nombre y apellido", "")).strip()
            if not nombre:
                continue

            coincidencias = mapa_hilos.get(normalizar(nombre), [])
            if len(coincidencias) == 0:
                sin_hilo.append(nombre)
                continue
            if len(coincidencias) > 1:
                multiples.append(nombre)
                continue

            hilo = coincidencias[0]
            try:
                datos = await leer_hilo(hilo)
            except discord.Forbidden:
                errores_acceso.append(nombre)
                continue
            except discord.HTTPException as error:
                print(f"Error leyendo hilo {hilo.id}: {error}")
                errores_acceso.append(nombre)
                continue

            if not datos["telefono"] and not datos["domicilio"]:
                sin_datos.append(nombre)
                continue

            contactos.append({
                "nombre": nombre,
                "telefono": datos["telefono"],
                "domicilio": datos["domicilio"]
            })

        if contactos:
            guardado = await ejecutar_google({
                "action": "actualizar_contactos",
                "contactos": contactos
            })
        else:
            guardado = {"ok": True, "resultado": {"actualizados": 0, "sin_cambios": 0}}

        if not isinstance(guardado, dict) or guardado.get("ok") is False:
            await responder_privado(
                interaction,
                "❌ Encontré datos en Discord, pero Google Sheets no pudo guardarlos: "
                + obtener_mensaje(guardado)
            )
            return

        resumen = guardado.get("resultado", {})
        actualizados = resumen.get("actualizados", 0)
        sin_cambios = resumen.get("sin_cambios", 0)

        lineas = [
            "## 📋 Actualización de teléfonos y domicilios",
            f"**Empleados activos revisados:** {len(empleados)}",
            f"**Hilos encontrados y procesados:** {len(empleados) - len(sin_hilo) - len(multiples)}",
            f"**Filas con datos nuevos guardados:** {actualizados}",
            f"**Sin cambios (ya tenían datos):** {sin_cambios}"
        ]

        def agregar_lista(titulo, lista):
            if lista:
                muestra = ", ".join(lista[:12])
                if len(lista) > 12:
                    muestra += f" y {len(lista) - 12} más"
                lineas.append(f"**{titulo} ({len(lista)}):** {muestra}")

        agregar_lista("Sin hilo coincidente", sin_hilo)
        agregar_lista("Coincidencia duplicada; requiere revisión", multiples)
        agregar_lista("Sin teléfono ni domicilio identificables", sin_datos)
        agregar_lista("Sin acceso al hilo / error de lectura", errores_acceso)

        await responder_privado(interaction, "\n".join(lineas)[:1950])

    except discord.Forbidden:
        await responder_privado(
            interaction,
            "❌ No tengo acceso al canal o a algunos hilos privados. "
            "Comprobá permisos y que Contratabot sea miembro de esos hilos."
        )
    except Exception as error:
        print(f"Error en actualización de datos: {error}")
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
    hash = discord.ui.TextInput(
        label="Hash o nombre completo",
        placeholder="Ingrese el Hash o nombre y apellido",
        max_length=100
    )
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
    hash = discord.ui.TextInput(
        label="Hash o nombre completo",
        placeholder="Ingrese el Hash o nombre y apellido",
        max_length=100
    )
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
        title="🔧 KING AUTO SERVICE | CONTRATABOT",
        description=(
            "# SISTEMA DE GESTIÓN DE EMPLEADOS\n"
            "**Administrá el personal de King Auto Service desde un solo lugar.**\n\n"
            "Gestioná altas, bajas, modificaciones, reincorporaciones y consultas "
            "de manera rápida y sencilla.\n\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            "## 👥 GESTIÓN DE EMPLEADOS\n"
            "**Seleccioná una opción para continuar.**"
        ),
        color=discord.Color.from_rgb(210, 18, 35)
    )
    embed.set_footer(text="KING AUTO SERVICE · SISTEMA DE ADMINISTRACIÓN")

    try:
        panel_anterior = None
        banner_anterior = None
        async for mensaje in canal.history(limit=100):
            if mensaje.author != bot.user:
                continue
            if mensaje.embeds and mensaje.embeds[0].title in (
                "KING AUTO SERVICE", "🔧 KING AUTO SERVICE | CONTRATABOT"
            ):
                panel_anterior = mensaje
            if any(adjunto.filename == BANNER_FILENAME for adjunto in mensaje.attachments):
                banner_anterior = mensaje
            if panel_anterior and banner_anterior:
                break

        if os.path.isfile(BANNER_PATH):
            # Discord muestra las imágenes de los embeds debajo del texto.
            # Por eso el banner se publica como mensaje independiente arriba del panel.
            if panel_anterior:
                await panel_anterior.delete()
            if banner_anterior:
                await banner_anterior.delete()

            # Publicar el banner dentro de un embed independiente.
            # Así Discord lo limita al mismo ancho visual que el embed del panel,
            # en lugar de mostrarlo como una imagen adjunta más ancha.
            banner_embed = discord.Embed(color=discord.Color.from_rgb(25, 25, 25))
            banner_embed.set_image(url=f"attachment://{BANNER_FILENAME}")
            await canal.send(
                embed=banner_embed,
                file=discord.File(BANNER_PATH, filename=BANNER_FILENAME)
            )
            await canal.send(embed=embed, view=PanelView())
            texto = "✅ Panel actualizado: banner y panel con el mismo ancho visual."
        else:
            if panel_anterior:
                await panel_anterior.edit(embed=embed, view=PanelView(), attachments=[])
            else:
                await canal.send(embed=embed, view=PanelView())
            texto = "⚠️ El panel se publicó sin banner porque no se encontró el archivo kas_banner.png."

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
