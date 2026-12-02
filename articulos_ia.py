"""Borradores de artículos para Google (SEO): Claude los escribe, la doctora los revisa y aprueba.

Nada de lo que sale de aquí se publica solo: se guarda como borrador en la tabla `articulos`
y solo pasa a la web cuando alguien lo aprueba en el panel (/admin/articulos).
"""
import json
import os
import re
import unicodedata

from markupsafe import Markup, escape

import contenido_sitio

try:
    import anthropic
except ImportError:  # el resto de la web funciona sin el SDK
    anthropic = None

MODEL = os.getenv('ARTICULOS_MODEL', 'claude-opus-5-5')

# Temas de reserva cuando aún no hay suficientes conversaciones de Sofía.
TEMAS_BASE = [
    "¿Duele la colposcopía? Qué esperar del examen",
    "¿Puedo hacerme el Papanicolaou con la menstruación?",
    "¿Cuándo hacerse el primer ultrasonido del embarazo?",
    "Flujo vaginal: cuándo es normal y cuándo consultar",
    "Menstruación irregular: causas frecuentes y cuándo ir a la ginecóloga",
    "Síntomas de infección urinaria en la mujer y qué hacer",
    "Métodos anticonceptivos: cómo elegir el adecuado",
    "Síntomas de la menopausia y cómo aliviarlos",
    "Quistes en los ovarios: qué son y cuándo preocuparse",
    "Virus del papiloma humano (VPH): lo que toda mujer debe saber",
    "Dolor pélvico: causas comunes en la mujer",
    "Ácido fólico antes y durante el embarazo",
]

# Páginas que ya existen en la web, para no repetir el mismo tema.
PAGINAS_EXISTENTES = [
    "Ginecóloga en Santo Domingo Este",
    "Control de embarazo / control prenatal",
    "Chequeo ginecológico de rutina",
    "Ginecóloga que acepta ARS (seguros médicos)",
    "Primera consulta ginecológica: qué esperar",
    "Ginecóloga en kreyòl (pacientes haitianas)",
]

_client = None


def disponible():
    return anthropic is not None and bool(os.getenv('ANTHROPIC_API_KEY'))


def _get_client():
    global _client
    if _client is None:
        # Un artículo puede tardar 1-3 minutos: timeout amplio (corre en segundo plano).
        _client = anthropic.Anthropic(timeout=600.0, max_retries=2)
    return _client


def slugify(texto, max_palabras=8):
    s = unicodedata.normalize('NFKD', str(texto or '')).encode('ascii', 'ignore').decode('ascii').lower()
    palabras = re.findall(r'[a-z0-9]+', s)
    vacias = {'de', 'la', 'el', 'los', 'las', 'y', 'en', 'un', 'una', 'que', 'del', 'al', 'lo', 'por', 'con', 'para', 'a'}
    utiles = [p for p in palabras if p not in vacias] or palabras
    return '-'.join(utiles[:max_palabras])[:90].strip('-') or 'articulo'


# --------------------------------------------------------------------------- Claude

def _llamar(system, contenido, schema, max_tokens, effort):
    client = _get_client()
    with client.messages.stream(
        model=MODEL,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": contenido}],
        extra_body={"output_config": {"effort": effort,
                                      "format": {"type": "json_schema", "schema": schema}}},
    ) as stream:
        msg = stream.get_final_message()
    if msg.stop_reason == 'refusal':
        raise RuntimeError('Claude no quiso escribir sobre este tema.')
    if msg.stop_reason == 'max_tokens':
        raise RuntimeError('La respuesta de Claude quedó cortada (demasiado larga).')
    texto = next((b.text for b in msg.content if b.type == 'text'), '')
    return json.loads(texto)


_ESQUEMA_TEMAS = {
    "type": "object",
    "properties": {
        "temas": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "tema": {"type": "string"},
                    "motivo": {"type": "string"},
                },
                "required": ["tema", "motivo"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["temas"],
    "additionalProperties": False,
}


def proponer_temas(preguntas_pacientes, titulos_existentes, cantidad=2):
    """Elige temas de artículo a partir de lo que preguntan las pacientes. Devuelve [{'tema','motivo'}]."""
    system = (
        "Eres editor de contenido del consultorio de la Dra. Shirley Ramírez, ginecóloga y obstetra en "
        "Santo Domingo Este, República Dominicana. Eliges temas para artículos de la web que respondan dudas "
        "reales que las mujeres buscan en Google. Reglas:\n"
        "- Cada tema es UNA pregunta o duda concreta de salud ginecológica u obstétrica (no temas amplios).\n"
        "- Prioriza lo que más se repite en las preguntas de las pacientes.\n"
        "- No repitas ni parafrasees temas que ya existen.\n"
        "- Nada sobre precios, horarios, seguros o cómo agendar: eso ya está en la web.\n"
        "- Escribe el tema como lo buscaría una paciente en Google, en español."
    )
    contenido = (
        f"Quiero {cantidad} tema(s).\n\n"
        "Temas que YA existen en la web (no repetir):\n- " + "\n- ".join(titulos_existentes or ['(ninguno)']) +
        "\n\nPreguntas recientes de pacientes a la asistente virtual (anónimas):\n" +
        (preguntas_pacientes.strip() or '(todavía no hay preguntas; propón dudas frecuentes en consulta ginecológica)')
    )
    datos = _llamar(system, contenido, _ESQUEMA_TEMAS, max_tokens=4000, effort='low')
    temas = []
    for t in datos.get('temas') or []:
        tema = re.sub(r'\s+', ' ', str(t.get('tema') or '')).strip()[:200]
        if tema:
            temas.append({'tema': tema, 'motivo': str(t.get('motivo') or '').strip()[:400]})
    return temas[:cantidad]


_ESQUEMA_ARTICULO = {
    "type": "object",
    "properties": {
        "titulo": {"type": "string"},
        "slug": {"type": "string"},
        "meta_descripcion": {"type": "string"},
        "resumen": {"type": "string"},
        "cuerpo": {"type": "string"},
        "preguntas": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "pregunta": {"type": "string"},
                    "respuesta": {"type": "string"},
                },
                "required": ["pregunta", "respuesta"],
                "additionalProperties": False,
            },
        },
        "puntos_a_revisar": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["titulo", "slug", "meta_descripcion", "resumen", "cuerpo", "preguntas", "puntos_a_revisar"],
    "additionalProperties": False,
}


def _prompt_articulo():
    servicios = ', '.join(contenido_sitio.SERVICIOS_GINECOLOGIA + contenido_sitio.SERVICIOS_OBSTETRICIA)
    return (
        "Escribes artículos de salud para la web de la Dra. Shirley Ramírez, ginecóloga y obstetra en "
        "Santo Domingo Este, República Dominicana. La doctora revisará y firmará cada artículo antes de "
        "publicarlo, así que tu trabajo es dejarle un borrador excelente y honesto.\n\n"
        f"Sobre la doctora: {contenido_sitio.FORMACION}. Tiene {contenido_sitio.EXPERIENCIA}.\n"
        f"Servicios del consultorio: {servicios}.\n\n"
        "LECTORA: una mujer dominicana que buscó su duda en Google, a menudo preocupada. Escribe en español "
        "de República Dominicana, tuteando, con frases cortas, cálido y claro, sin tecnicismos (si usas uno, "
        "explícalo).\n\n"
        "RIGOR MÉDICO (lo más importante):\n"
        "- Solo información aceptada por guías actuales (OMS, ACOG, Ministerio de Salud Pública RD). Si hay "
        "debate o depende del caso, dilo.\n"
        "- No inventes estadísticas, estudios, porcentajes ni citas. Si no estás segura de una cifra, no la pongas.\n"
        "- No des dosis ni nombres comerciales de medicamentos. No prometas curas ni resultados.\n"
        "- Incluye cuándo consultar y las señales de alarma que requieren ir a emergencias, si aplican.\n"
        "- No diagnostiques: el artículo orienta, la consulta decide.\n\n"
        "SOBRE EL CONSULTORIO: no afirmes cómo se hace algo en este consultorio (duración, anestesia, "
        "equipos, precios, si se hace el mismo día). Habla en general (\"normalmente\", \"en la consulta\"). "
        "Si un dato del consultorio mejoraría el artículo, ponlo en puntos_a_revisar para que la doctora lo añada.\n\n"
        "CAMPOS:\n"
        "- titulo: pregunta o frase como la busca la paciente, máx. 70 caracteres.\n"
        "- slug: 3 a 7 palabras en minúsculas sin tildes separadas por guiones.\n"
        "- meta_descripcion: 140-155 caracteres, responde la duda y menciona Santo Domingo Este solo si suena natural.\n"
        "- resumen: 2 o 3 frases que respondan directamente la pregunta (aparece arriba del artículo).\n"
        "- cuerpo: 600 a 900 palabras. Formato permitido SOLO: subtítulos con \"## \" al inicio de línea, "
        "párrafos separados por una línea en blanco, listas con \"- \" al inicio de línea y **negritas** "
        "(pocas, solo lo clave). Sin HTML, sin enlaces, sin título principal, sin preguntas frecuentes y sin "
        "llamado a agendar (la página ya los añade).\n"
        "- preguntas: 3 a 5 preguntas frecuentes distintas del cuerpo, respuesta de 1 a 3 frases cada una.\n"
        "- puntos_a_revisar: lista corta y concreta para la doctora: afirmaciones médicas que conviene "
        "confirmar y datos del consultorio que podría añadir. Si no hay, lista vacía."
    )


def escribir_articulo(tema, preguntas_relacionadas='', titulos_existentes=None):
    contenido = f"Tema del artículo: {tema}\n"
    if titulos_existentes:
        contenido += "\nArtículos y páginas que ya existen (no repetir su contenido):\n- " + "\n- ".join(titulos_existentes) + "\n"
    if preguntas_relacionadas.strip():
        contenido += ("\nPreguntas recientes de pacientes a la asistente virtual (anónimas). Usa SOLO las que tengan "
                      "que ver con el tema, para hablar con sus palabras y resolver sus dudas reales; ignora el resto:\n"
                      + preguntas_relacionadas.strip()[:8000])
    datos = _llamar(_prompt_articulo(), contenido, _ESQUEMA_ARTICULO, max_tokens=24000, effort='high')
    return limpiar_articulo(datos)


def _texto_plano(s, maximo):
    s = re.sub(r'<[^>]{0,200}>', '', str(s or ''))  # sin etiquetas HTML
    return s.strip()[:maximo]


def limpiar_articulo(datos):
    titulo = re.sub(r'\s+', ' ', _texto_plano(datos.get('titulo'), 200))
    preguntas = []
    for p in datos.get('preguntas') or []:
        q = re.sub(r'\s+', ' ', _texto_plano(p.get('pregunta'), 300))
        r = _texto_plano(p.get('respuesta'), 1500)
        if q and r:
            preguntas.append({'pregunta': q, 'respuesta': r})
    if not titulo or not str(datos.get('cuerpo') or '').strip():
        raise RuntimeError('El borrador llegó incompleto.')
    return {
        'titulo': titulo,
        'slug': slugify(datos.get('slug') or titulo),
        'meta_descripcion': re.sub(r'\s+', ' ', _texto_plano(datos.get('meta_descripcion'), 300)),
        'resumen': _texto_plano(datos.get('resumen'), 1500),
        'cuerpo': _texto_plano(datos.get('cuerpo'), 30000),
        'preguntas': preguntas[:8],
        'puntos_a_revisar': [_texto_plano(x, 500) for x in (datos.get('puntos_a_revisar') or []) if str(x).strip()][:12],
    }


# --------------------------------------------------------------------------- Mostrar en la web

def _inline(texto):
    s = str(escape(texto))
    return re.sub(r'\*\*([^*\n]{1,300})\*\*', r'<strong>\1</strong>', s).replace('**', '')


def cuerpo_a_html(texto):
    """Formato sencillo (## subtítulos, párrafos, listas con -, **negritas**) -> HTML seguro."""
    html, parrafo, lista = [], [], []

    def cerrar():
        if parrafo:
            html.append('<p>' + _inline(' '.join(parrafo)) + '</p>')
            parrafo.clear()
        if lista:
            html.append('<ul>' + ''.join(f'<li>{_inline(i)}</li>' for i in lista) + '</ul>')
            lista.clear()

    for linea in str(texto or '').replace('\r\n', '\n').split('\n'):
        l = linea.strip()
        if not l:
            cerrar()
        elif l.startswith('#'):
            cerrar()
            nivel = 3 if l.startswith('###') else 2
            titulo = l.lstrip('#').strip()
            if titulo:
                html.append(f'<h{nivel}>{_inline(titulo)}</h{nivel}>')
        elif re.match(r'^[-*•]\s+', l):
            if parrafo:
                cerrar()
            lista.append(re.sub(r'^[-*•]\s+', '', l))
        else:
            if lista:
                cerrar()
            parrafo.append(l)
    cerrar()
    return Markup('\n'.join(html))


def texto_plano_resumen(texto):
    """Para JSON-LD y metadatos: sin ** ni #."""
    return re.sub(r'\s+', ' ', re.sub(r'[*#]', '', str(texto or ''))).strip()
