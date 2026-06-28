"""
BLANDINO LEADS BOT — Listener v2.2
====================================
Cambios v2.2:
  - /asignar muestra botones con nombres de asesores
  - /agregar permite cargar prospectos manuales desde Telegram
"""

import asyncio
import aiohttp
import json
import re
import os
import logging
from datetime import datetime
from urllib.parse import quote
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN       = os.getenv("BOT_TOKEN", "")
APPS_SCRIPT_URL = os.getenv("APPS_SCRIPT_URL", "")
ADMIN_CHAT_ID   = os.getenv("ADMIN_CHAT_ID", "")

if not BOT_TOKEN:
    raise RuntimeError("Falta BOT_TOKEN en .env")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler("bot_listener.log", encoding="utf-8"),
        logging.StreamHandler()
    ]
)
log = logging.getLogger(__name__)

BASE_URL = f"https://api.telegram.org/bot{BOT_TOKEN}"

MENSAJE_WHATSAPP = (
    "Hola, espero se encuentre muy bien.\n\n"
    "Le escribo porque actualmente muchas familias estan tomando decisiones "
    "preventivas para proteger su tranquilidad y evitar gastos inesperados.\n\n"
    "Existen alternativas accesibles que permiten mantener respaldo familiar "
    "sin afectar el presupuesto mensual.\n\n"
    "Trabajo junto a Blandino orientando personas sobre opciones modernas de "
    "prevision familiar. Si le interesa conocer mas, con gusto puedo explicarle "
    "sin compromiso."
)

ESTADO_ASIGNAR = {}
ESTADO_AGREGAR = set()

async def get_updates(session, offset=0):
    try:
        url = f"{BASE_URL}/getUpdates"
        async with session.get(url,
                               params={"offset": offset, "timeout": 30},
                               timeout=aiohttp.ClientTimeout(total=35)) as r:
            data = await r.json()
            return data.get("result", [])
    except Exception as e:
        log.warning(f"getUpdates error: {e}")
        return []

async def send_message(session, chat_id, texto, reply_markup=None):
    try:
        url     = f"{BASE_URL}/sendMessage"
        payload = {"chat_id": chat_id, "text": texto, "parse_mode": "Markdown"}
        if reply_markup:
            payload["reply_markup"] = json.dumps(reply_markup)
        async with session.post(url, json=payload,
                                timeout=aiohttp.ClientTimeout(total=15)) as r:
            return await r.json()
    except Exception as e:
        log.error(f"send_message error: {e}")
        return {}

async def answer_callback(session, callback_id, texto=""):
    try:
        url = f"{BASE_URL}/answerCallbackQuery"
        async with session.post(url, json={
            "callback_query_id": callback_id, "text": texto
        }, timeout=aiohttp.ClientTimeout(total=10)) as r:
            pass
    except Exception as e:
        log.error(f"answerCallback error: {e}")

async def llamar_apps_script(session, payload):
    try:
        connector = aiohttp.TCPConnector(ssl=False)
        async with aiohttp.ClientSession(connector=connector) as s:
            async with s.post(APPS_SCRIPT_URL, json=payload,
                              timeout=aiohttp.ClientTimeout(total=60),
                              allow_redirects=True,
                              headers={"Content-Type": "application/json"}) as resp:
                texto = await resp.text()
                m = re.search(r'\{.*\}', texto, re.DOTALL)
                if m:
                    return json.loads(m.group())
                return {"ok": False, "error": "Sin JSON"}
    except Exception as e:
        log.error(f"Apps Script error: {e}")
        return {"ok": False, "error": str(e)}

def es_supervisor(chat_id):
    return str(chat_id) == str(ADMIN_CHAT_ID)

async def cmd_pendientes(session, chat_id):
    await send_message(session, chat_id, "Consultando prospectos pendientes...")
    r = await llamar_apps_script(session, {"accion": "obtener_pendientes"})
    if r.get("ok"):
        msg = (
            f"*Prospectos pendientes*\n\n"
            f"Sin asignar: *{r.get('pendientes', 0)}*\n"
            f"Asesores activos: *{r.get('asesores_activos', 0)}*\n\n"
            f"Usa /asignar para distribuir."
        )
    else:
        msg = f"Error: {r.get('error', 'desconocido')}"
    await send_message(session, chat_id, msg)

async def cmd_asignar_menu(session, chat_id):
    await send_message(session, chat_id, "Cargando asesores...")
    r = await llamar_apps_script(session, {"accion": "listar_asesores"})
    if not r.get("ok"):
        await send_message(session, chat_id, f"Error: {r.get('error', 'desconocido')}")
        return
    asesores = r.get("asesores", [])
    if not asesores:
        await send_message(session, chat_id, "No hay asesores registrados.")
        return
    botones = []
    for a in asesores:
        nombre    = a.get("nombre", "Sin nombre")
        telegram  = a.get("telegram", "")
        asignados = a.get("asignados", 0)
        botones.append([{
            "text": f"{nombre} ({asignados} asignados)",
            "callback_data": f"selasesor|{telegram}|{nombre}"
        }])
    botones.append([{"text": "Cancelar", "callback_data": "selasesor|cancelar|"}])
    await send_message(session, chat_id, "*Selecciona el asesor:*",
                       reply_markup={"inline_keyboard": botones})

async def cmd_asesores(session, chat_id):
    await send_message(session, chat_id, "Consultando asesores...")
    r = await llamar_apps_script(session, {"accion": "listar_asesores"})
    if r.get("ok"):
        asesores = r.get("asesores", [])
        if not asesores:
            msg = "No hay asesores registrados."
        else:
            msg = "*Asesores activos:*\n\n"
            for a in asesores:
                msg += (
                    f"*{a.get('nombre', 'Sin nombre')}*\n"
                    f"   ID: `{a.get('telegram', '')}`\n"
                    f"   Asignados: {a.get('asignados', 0)}\n"
                    f"   Contactados: {a.get('contactados', 0)}\n\n"
                )
            msg += "Para asignar usa /asignar"
    else:
        msg = f"Error: {r.get('error', 'desconocido')}"
    await send_message(session, chat_id, msg)

async def ejecutar_asignacion(session, chat_id, cantidad, telegram_asesor, nombre_asesor):
    await send_message(session, chat_id,
                       f"Asignando *{cantidad}* prospectos a *{nombre_asesor}*...")
    r = await llamar_apps_script(session, {
        "accion":          "asignar_a_asesor",
        "telegram_asesor": str(telegram_asesor),
        "cantidad":        int(cantidad),
    })
    if r.get("ok"):
        asignados     = r.get("asignados", 0)
        nombre_asesor = r.get("nombre_asesor", nombre_asesor)
        prospectos    = r.get("prospectos", [])
        await send_message(session, chat_id,
                           f"*{asignados} prospectos asignados a {nombre_asesor}*\n"
                           f"Enviando al Telegram del asesor...")
        enviados = 0
        for p in prospectos:
            ok = await enviar_prospecto_asesor(session, p, telegram_asesor)
            if ok:
                enviados += 1
            await asyncio.sleep(0.8)
        await send_message(session, chat_id,
                           f"*Completado*\n"
                           f"Enviados al Telegram: *{enviados}/{asignados}*\n"
                           f"Marcados como ASIGNADO en el Sheet.")
    else:
        await send_message(session, chat_id,
                           f"Error al asignar: {r.get('error', 'desconocido')}")

async def enviar_prospecto_asesor(session, p, chat_destino):
    try:
        negocio  = p.get("negocio", "")
        zona     = p.get("zona", "")
        telefono = p.get("telefono", "")
        fuente   = p.get("fuente", "")
        score    = p.get("score", 0)
        tipo     = p.get("tipo", "persona")
        esp      = p.get("especialidad", "")
        tel_wa = re.sub(r'\D', '', telefono)
        if tel_wa and not tel_wa.startswith("1") and len(tel_wa) == 10:
            tel_wa = "1" + tel_wa
        EMOJI_TIPO = {
            "persona": "👤", "abogado": "⚖️", "ingeniero": "🔧",
            "contador": "📊", "enfermera": "💉", "arquitecto": "🏛️",
            "medico_pediatra": "👶", "medico_alergista": "🤧",
            "medico_general": "🩺", "medico_neumólogo": "🫁", "psicologo": "🧠",
        }
        def estrellas(s):
            if s >= 8:   return "⭐⭐⭐"
            elif s >= 5: return "⭐⭐"
            elif s >= 3: return "⭐"
            return ""
        emoji_t  = EMOJI_TIPO.get(tipo, "👤")
        label    = esp if esp else tipo.replace("_", " ").upper()
        nombre_s = re.sub(r'[_*\[\]()~`>#+=|{}.!-]', ' ', negocio)
        wa_url   = f"https://wa.me/{tel_wa}?text={quote(MENSAJE_WHATSAPP)}" if tel_wa else "https://wa.me/"
        clave    = negocio[:30].replace("|", "")
        msg = (
            f"{emoji_t} *{label}* {estrellas(score)}\n\n"
            f"👤 *Nombre:* {nombre_s}\n"
            f"📍 *Zona:* {zona}\n"
            f"📞 *Telefono:* {telefono if telefono else 'No disponible'}\n"
            f"📋 *Fuente:* {fuente}"
        )
        kb = {"inline_keyboard": [
            [{"text": "📲 ENVIAR WHATSAPP", "url": wa_url}],
            [{"text": "✅ Contactado",  "callback_data": f"estado|Contactado|{clave}"},
             {"text": "🔥 Interesado",  "callback_data": f"estado|Interesado|{clave}"},
             {"text": "❌ No interesa", "callback_data": f"estado|No_interesa|{clave}"}]
        ]}
        url = f"{BASE_URL}/sendMessage"
        async with session.post(url, json={
            "chat_id": chat_destino, "text": msg,
            "parse_mode": "Markdown", "reply_markup": json.dumps(kb)
        }, timeout=aiohttp.ClientTimeout(total=15)) as resp:
            r = await resp.json()
            return r.get("ok", False)
    except Exception as e:
        log.error(f"enviar_prospecto_asesor error: {e}")
        return False

async def cmd_agregar(session, chat_id):
    ESTADO_AGREGAR.add(chat_id)
    await send_message(session, chat_id,
                       "*Envia los prospectos asi:*\n"
                       "`Nombre | Telefono`\n\n"
                       "Ejemplo:\n"
                       "`Wailyn | 8494758439`\n"
                       "`Victoria | 8494758425`\n"
                       "`Angel | 8494758433`\n\n"
                       "Puedes enviar varios a la vez, uno por linea.\n"
                       "Escribe /cancelar para salir.")

async def procesar_prospectos_manuales(session, chat_id, texto):
    lineas = [l.strip() for l in texto.strip().split("\n") if l.strip()]
    prospectos = []
    for linea in lineas:
        if "|" not in linea:
            continue
        partes = linea.split("|", 1)
        nombre   = partes[0].strip()
        telefono = re.sub(r"\D", "", partes[1].strip())
        if not nombre or not telefono:
            continue
        if len(telefono) == 10:
            telefono = "1" + telefono
        prospectos.append({"nombre": nombre, "telefono": telefono})
    if not prospectos:
        await send_message(session, chat_id,
                           "No entendi el formato. Usa:\n"
                           "`Nombre | Telefono`\n\n"
                           "Ejemplo:\n`Wailyn | 8494758439`")
        return
    agregados  = 0
    duplicados = 0
    for p in prospectos:
        r = await llamar_apps_script(session, {
            "accion":   "agregar_prospecto",
            "negocio":  p["nombre"],
            "telefono": p["telefono"],
            "tipo":     "persona",
            "zona":     "",
            "correo":   "",
            "fuente":   "Manual",
            "score":    7,
        })
        if r.get("ok"):
            agregados += 1
        elif "Duplicado" in str(r.get("error", "")):
            duplicados += 1
    ESTADO_AGREGAR.discard(chat_id)
    await send_message(session, chat_id,
                       f"*{agregados} prospectos agregados*\n"
                       f"{duplicados} duplicados ignorados\n\n"
                       f"Usa /asignar para distribuirlos.")

async def cmd_stats(session, chat_id):
    r = await llamar_apps_script(session, {"accion": "obtener_stats"})
    if r.get("ok"):
        s = r.get("stats", {})
        msg = (
            f"*Estadisticas Blandino CRM*\n\n"
            f"Total: *{s.get('total', 0)}*\n"
            f"Pendientes: *{s.get('pendientes', 0)}*\n"
            f"Asignados: *{s.get('asignados', 0)}*\n"
            f"Contactados: *{s.get('contactados', 0)}*\n"
            f"Interesados: *{s.get('interesados', 0)}*\n"
            f"Cerrados: *{s.get('cerrados', 0)}*\n\n"
            f"Tasa contacto: *{s.get('tasa_contacto', 0)}%*"
        )
        ranking = s.get("ranking_asesores", [])
        if ranking:
            msg += "\n\n*Ranking:*\n"
            for i, a in enumerate(ranking[:5], 1):
                msg += f"{i}. {a.get('nombre')} - {a.get('cerrados', 0)} cerrados\n"
    else:
        msg = "No se pudieron obtener las estadisticas."
    await send_message(session, chat_id, msg)

async def cmd_start(session, chat_id, usuario):
    nombre   = (usuario.get("first_name", "") + " " + usuario.get("last_name", "")).strip()
    username = usuario.get("username", "")
    r = await llamar_apps_script(session, {
        "accion":   "registrar_asesor",
        "chat_id":  str(chat_id),
        "nombre":   nombre,
        "username": username or "",
    })
    if r.get("ok"):
        msg = (
            f"*Bienvenido a Blandino Leads, {nombre}!*\n\n"
            f"Quedaste registrado como asesor.\n"
            f"Tu ID: `{chat_id}`\n\n"
            f"El supervisor te asignara prospectos pronto."
        )
    elif "Ya registrado" in str(r.get("error", "")):
        msg = f"*Hola de nuevo, {nombre}!*\n\nYa estas registrado.\nTu ID: `{chat_id}`"
    else:
        msg = f"*Hola {nombre}!*\n\nTu ID: `{chat_id}`"
    await send_message(session, chat_id, msg)
    if ADMIN_CHAT_ID and str(chat_id) != str(ADMIN_CHAT_ID):
        await send_message(session, ADMIN_CHAT_ID,
                           f"*Nuevo asesor registrado*\n{nombre}\nID: `{chat_id}`\n\n"
                           f"Para asignarle usa /asignar")

async def cmd_id(session, chat_id, usuario):
    await send_message(session, chat_id,
                       f"*Tu ID de Telegram*\n\n`{chat_id}`\n\n"
                       f"Comparte este numero con el supervisor.")

async def cmd_mis_prospectos(session, chat_id):
    r = await llamar_apps_script(session, {"accion": "mis_prospectos", "chat_id": str(chat_id)})
    if r.get("ok"):
        msg = (
            f"*Tus prospectos*\n\n"
            f"Total: *{r.get('total', 0)}*\n"
            f"Pendientes: *{r.get('pendientes', 0)}*\n"
            f"Contactados: *{r.get('contactados', 0)}*\n"
            f"Interesados: *{r.get('interesados', 0)}*\n"
            f"Cerrados: *{r.get('cerrados', 0)}*"
        )
    else:
        msg = "No se pudo obtener tu informacion."
    await send_message(session, chat_id, msg)

async def cmd_ayuda(session, chat_id, es_sup):
    if es_sup:
        msg = (
            "*Blandino Leads Bot - Comandos Supervisor*\n\n"
            "/pendientes - Ver prospectos sin asignar\n"
            "/asesores - Ver lista de asesores\n"
            "/asignar - Seleccionar asesor y asignar prospectos\n"
            "/agregar - Agregar prospectos manuales\n"
            "/stats - Ver estadisticas\n"
            "/ayuda - Ver esta ayuda"
        )
    else:
        msg = (
            "*Blandino Leads Bot - Comandos Asesor*\n\n"
            "/start - Registrarte\n"
            "/id - Ver tu ID\n"
            "/misprospectos - Ver tus prospectos\n"
            "/ayuda - Ver esta ayuda"
        )
    await send_message(session, chat_id, msg)

async def procesar_update(session, update):
    try:
        if "callback_query" in update:
            cb      = update["callback_query"]
            data    = cb.get("data", "")
            chat_id = cb["message"]["chat"]["id"]
            partes  = data.split("|")
            if partes[0] == "selasesor":
                await answer_callback(session, cb["id"])
                if partes[1] == "cancelar":
                    ESTADO_ASIGNAR.pop(chat_id, None)
                    await send_message(session, chat_id, "Asignacion cancelada.")
                else:
                    telegram_asesor = partes[1]
                    nombre_asesor   = partes[2] if len(partes) > 2 else "Asesor"
                    ESTADO_ASIGNAR[chat_id] = {
                        "paso":            "esperando_cantidad",
                        "telegram_asesor": telegram_asesor,
                        "nombre_asesor":   nombre_asesor,
                    }
                    await send_message(session, chat_id,
                                       f"Asesor seleccionado: *{nombre_asesor}*\n\n"
                                       f"Cuantos prospectos quieres asignarle?\n"
                                       f"Escribe solo el numero (ej: `50`)")
                return
            if partes[0] == "estado" and len(partes) >= 3:
                nuevo_estado = partes[1]
                negocio      = partes[2]
                await llamar_apps_script(session, {
                    "accion":       "actualizar_estado",
                    "negocio":      negocio,
                    "nuevo_estado": nuevo_estado,
                    "asesor_id":    str(chat_id),
                })
                await answer_callback(session, cb["id"], f"Marcado como {nuevo_estado}")
            return

        msg = update.get("message")
        if not msg:
            return
        chat_id = msg["chat"]["id"]
        texto   = msg.get("text", "").strip()
        usuario = msg.get("from", {})
        es_sup  = es_supervisor(chat_id)
        if not texto:
            return

        log.info(f"Msg de {'SUPERVISOR' if es_sup else 'asesor'} {chat_id}: {texto[:60]}")

        # Flujo /agregar
        if chat_id in ESTADO_AGREGAR and es_sup:
            if texto.startswith("/cancelar"):
                ESTADO_AGREGAR.discard(chat_id)
                await send_message(session, chat_id, "Cancelado.")
            else:
                await procesar_prospectos_manuales(session, chat_id, texto)
            return

        # Flujo /asignar
        if chat_id in ESTADO_ASIGNAR and es_sup:
            estado = ESTADO_ASIGNAR[chat_id]
            if estado["paso"] == "esperando_cantidad":
                if texto.isdigit() and int(texto) > 0:
                    cantidad        = int(texto)
                    telegram_asesor = estado["telegram_asesor"]
                    nombre_asesor   = estado["nombre_asesor"]
                    ESTADO_ASIGNAR.pop(chat_id, None)
                    await ejecutar_asignacion(session, chat_id, cantidad,
                                              telegram_asesor, nombre_asesor)
                else:
                    await send_message(session, chat_id,
                                       "Escribe solo un numero valido. Ejemplo: `50`")
                return

        if texto.startswith("/pendientes") and es_sup:
            await cmd_pendientes(session, chat_id)
        elif texto.startswith("/asesores") and es_sup:
            await cmd_asesores(session, chat_id)
        elif texto.startswith("/asignar") and es_sup:
            partes = texto.split()
            if len(partes) == 3 and partes[1].isdigit():
                await ejecutar_asignacion(session, chat_id, int(partes[1]), partes[2], "Asesor")
            else:
                await cmd_asignar_menu(session, chat_id)
        elif texto.startswith("/agregar") and es_sup:
            await cmd_agregar(session, chat_id)
        elif texto.startswith("/stats"):
            await cmd_stats(session, chat_id)
        elif texto.startswith("/start"):
            await cmd_start(session, chat_id, usuario)
        elif texto.startswith("/id"):
            await cmd_id(session, chat_id, usuario)
        elif texto.startswith("/misprospectos"):
            await cmd_mis_prospectos(session, chat_id)
        elif texto.startswith("/ayuda") or texto.startswith("/help"):
            await cmd_ayuda(session, chat_id, es_sup)
        else:
            await send_message(session, chat_id,
                               "Comando no reconocido. Usa /ayuda.")

    except Exception as e:
        log.error(f"procesar_update error: {e}")

async def main():
    log.info("="*55)
    log.info("  BLANDINO LEADS BOT v2.2")
    log.info("  /asignar con menu de asesores")
    log.info("  /agregar para prospectos manuales")
    log.info("="*55)

    offset = 0
    async with aiohttp.ClientSession() as session:
        if ADMIN_CHAT_ID:
            await send_message(session, ADMIN_CHAT_ID,
                               "*Blandino Leads Bot v2.2 activo*\n\n"
                               "/pendientes\n"
                               "/asignar - menu de asesores\n"
                               "/agregar - agregar prospectos manuales\n"
                               "/asesores\n"
                               "/stats")
        while True:
            try:
                updates = await get_updates(session, offset)
                for update in updates:
                    await procesar_update(session, update)
                    offset = update["update_id"] + 1
            except KeyboardInterrupt:
                log.info("Bot detenido.")
                break
            except Exception as e:
                log.error(f"Loop error: {e}")
                await asyncio.sleep(5)

if __name__ == "__main__":
    asyncio.run(main())