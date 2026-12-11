"""Idiomas del sitio público: español (por defecto), inglés y kreyòl.

Cómo funciona
-------------
* Las mismas páginas sirven los tres idiomas. El idioma va en el prefijo de la dirección:
  /servicios (español), /en/servicios (inglés), /ht/servicios (kreyòl).
* PrefijoIdiomaMiddleware quita el prefijo antes de que Flask busque la ruta y lo pone como
  SCRIPT_NAME: así todas las rutas existentes funcionan igual y url_for() agrega el prefijo solo,
  de modo que el visitante sigue navegando en su idioma.
* Los textos se traducen en las plantillas con _('Texto en español'). Las traducciones están en
  translations/en.json y translations/ht.json (clave = texto en español). Si falta una traducción
  se muestra el español: nunca se rompe una página.
"""
import json
import os

IDIOMAS = ('es', 'en', 'ht')
IDIOMA_DEFECTO = 'es'
PREFIJOS = ('en', 'ht')

NOMBRES = {'es': 'Español', 'en': 'English', 'ht': 'Kreyòl'}
CODIGOS_HTML = {'es': 'es', 'en': 'en', 'ht': 'ht'}
OG_LOCALE = {'es': 'es_DO', 'en': 'en_US', 'ht': 'ht_HT'}

# Páginas ya traducidas: solo estas se indexan en /en/ y /ht/ (las demás llevan noindex
# en esos idiomas hasta que se traduzcan, para no publicar páginas a medio traducir).
PAGINAS_TRADUCIDAS = {
    'index', 'contact',                                            # etapa 1
    'request_appointment', 'pagar_consulta', 'pagar_consulta_ht',  # etapa 2
    'services', 'about', 'aesthetic_treatments',                   # etapa 3
    'cobro_pagar',                                                 # enlace de cobro (siempre noindex)
}

_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'translations')
_catalogos = {}
_mtimes = {}


def _cargar(idioma):
    """Lee translations/<idioma>.json (lo vuelve a leer si el archivo cambió)."""
    ruta = os.path.join(_DIR, f'{idioma}.json')
    try:
        mtime = os.path.getmtime(ruta)
    except OSError:
        return {}
    if _mtimes.get(idioma) != mtime:
        try:
            with open(ruta, encoding='utf-8') as f:
                datos = json.load(f)
            _catalogos[idioma] = {k: v for k, v in datos.items() if isinstance(v, str) and v.strip()}
            _mtimes[idioma] = mtime
        except (OSError, ValueError) as e:
            print(f"⚠️ i18n: no se pudo leer {ruta}: {e}")
            _catalogos.setdefault(idioma, {})
    return _catalogos.get(idioma, {})


_avisados = set()


def traducir(texto, idioma, **valores):
    """Devuelve el texto en el idioma pedido (o el español si no hay traducción)."""
    if idioma in PREFIJOS and texto:
        catalogo = _cargar(idioma)
        if texto in catalogo:
            texto = catalogo[texto]
        elif (idioma, texto) not in _avisados and len(_avisados) < 500:
            # Una vez por texto: así se ve en los registros qué falta (p. ej. un texto editado en la base de datos)
            _avisados.add((idioma, texto))
            print(f"⚠️ i18n: falta traducción [{idioma}]: {texto[:120]}")
    if valores:
        try:
            texto = texto.format(**valores)
        except (KeyError, IndexError, ValueError):
            pass
    return texto


class PrefijoIdiomaMiddleware:
    """Convierte /en/... y /ht/... en la ruta normal, guardando el idioma en el entorno WSGI."""

    def __init__(self, app):
        self.app = app

    def __call__(self, environ, start_response):
        ruta = environ.get('PATH_INFO') or '/'
        for idioma in PREFIJOS:
            prefijo = '/' + idioma
            if ruta == prefijo or ruta.startswith(prefijo + '/'):
                environ['SCRIPT_NAME'] = (environ.get('SCRIPT_NAME') or '') + prefijo
                environ['PATH_INFO'] = ruta[len(prefijo):] or '/'
                environ['sitio.idioma'] = idioma
                break
        return self.app(environ, start_response)
