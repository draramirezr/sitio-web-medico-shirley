# Versión simplificada del sitio web médico
# Dra. Shirley Ramírez - Ginecóloga y Obstetra

from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, make_response, send_file, session
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
import os
import sys
from datetime import datetime, timedelta
import hashlib
import json
import functools
import contenido_sitio
import i18n_sitio
import articulos_ia
from dotenv import load_dotenv
import secrets
import re
from markupsafe import escape
from io import BytesIO
import threading
import mimetypes
from urllib.parse import quote_plus

# For Windows consoles (cp1252) avoid UnicodeEncodeError on emoji logs
try:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# SendGrid para envío de emails (API en lugar de SMTP bloqueado por Railway)
try:
    from sendgrid import SendGridAPIClient
    from sendgrid.helpers.mail import Mail, Email, To, Content, Attachment, FileContent, FileName, FileType, Disposition, TrackingSettings, ClickTracking
    SENDGRID_AVAILABLE = True
    print("✅ SendGrid API disponible")
except ImportError:
    SENDGRID_AVAILABLE = False
    print("⚠️ SendGrid no disponible - instalar con: pip install sendgrid")

# Resend — alternativa recomendada (API simple, funciona en Railway)
try:
    import resend
    RESEND_AVAILABLE = True
    print("✅ Resend API disponible")
except ImportError:
    RESEND_AVAILABLE = False
    print("⚠️ Resend no disponible - instalar con: pip install resend")

# Importar MySQL (obligatorio)
import pymysql
pymysql.install_as_MySQLdb()
import base64

# Función para parsear MySQL URL
def parse_mysql_url(url):
    """Parsear URL de MySQL en formato: mysql://user:password@host:port/database"""
    import re
    if not url:
        return None
    
    pattern = r'mysql://([^:]+):([^@]+)@([^:]+):(\d+)/(.+)'
    match = re.match(pattern, url)
    
    if match:
        return {
            'user': match.group(1),
            'password': match.group(2),
            'host': match.group(3),
            'port': int(match.group(4)),
            'database': match.group(5),
            'charset': 'utf8mb4'
        }
    return None

# Importar sistema de optimización
try:
    from optimization_system import (
        cache_result, clear_cache, get_cache_stats, 
        optimize_database_connection, compress_response,
        add_security_headers, add_cache_headers, optimize_query,
        get_performance_stats
    )
    OPTIMIZATION_AVAILABLE = True
    print("✅ Sistema de optimización cargado")
except ImportError as e:
    print(f"⚠️ Sistema de optimización no disponible: {e}")
    OPTIMIZATION_AVAILABLE = False
    
    # Funciones dummy para fallback
    def cache_result(expiration_seconds=300):
        def decorator(func):
            return func
        return decorator
    
    def clear_cache(): pass
    def get_cache_stats(): return {}
    def compress_response(response): return response
    def add_security_headers(response): return response
    def add_cache_headers(response, max_age=3600): return response
    def optimize_query(query, params=None): return query
    def get_performance_stats(): return {}

# Importar templates de email
try:
    from email_templates import (
        template_contacto,
        template_cita,
        template_recuperacion,
        template_constancia_pdf,
        template_factura,
        template_confirmacion_cita,
        template_nueva_contrasena,
        template_recordatorio_anual,
        template_recordatorio_cita_24h,
        ASUNTOS_CITA_PACIENTE,
    )
    EMAIL_TEMPLATES_AVAILABLE = True
except ImportError as e:
    print(f"⚠️ Email templates no disponibles: {e}")
    EMAIL_TEMPLATES_AVAILABLE = False
    
    # Funciones dummy para evitar errores
    def template_contacto(*args): return "Email template no disponible"
    def template_cita(*args): return "Email template no disponible"
    def template_recuperacion(*args): return "Email template no disponible"
    def template_constancia_pdf(*args): return "Email template no disponible"
    def template_factura(*args): return "Email template no disponible"
    def template_confirmacion_cita(*args, **kwargs): return "Email template no disponible"
    def template_nueva_contrasena(*args): return "Email template no disponible"
    def template_recordatorio_anual(*args): return "Email template no disponible"
    def template_recordatorio_cita_24h(*args, **kwargs): return "Email template no disponible"
    ASUNTOS_CITA_PACIENTE = {'es': {}}

# Importar Flask-Compress de forma opcional
try:
    from flask_compress import Compress
    COMPRESS_AVAILABLE = True
except ImportError:
    COMPRESS_AVAILABLE = False
    print("⚠️  Flask-Compress no disponible. Instalar con: pip install Flask-Compress")

# Rate limiting simple (sin dependencias externas)
from collections import defaultdict
from threading import Lock
from functools import wraps

# Almacén de intentos de login
login_attempts = defaultdict(list)
login_attempts_lock = Lock()

# Importar middleware de seguridad
try:
    from security_middleware import add_security_headers as apply_security_middleware_headers
    from security_middleware import log_security_event
    SECURITY_MIDDLEWARE_AVAILABLE = True
    print("✅ Security middleware cargado")
except ImportError as e:
    SECURITY_MIDDLEWARE_AVAILABLE = False
    print(f"⚠️  Security middleware no disponible: {e}")

    def apply_security_middleware_headers(response):
        return response

    def log_security_event(event_type, details=None):
        pass

# Importar ReportLab de forma opcional
try:
    from reportlab.lib.pagesizes import letter, A4
    from reportlab.lib import colors
    from reportlab.lib.units import inch
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, Image
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
    REPORTLAB_AVAILABLE = True
except ImportError:
    REPORTLAB_AVAILABLE = False
    print("⚠️  ReportLab no disponible. Instalar con: pip install reportlab")

# Cargar variables de entorno
load_dotenv()

# Asegurar tipos MIME correctos para assets modernos
# (Evita que .webp salga como image/jpeg o application/octet-stream en algunos entornos)
mimetypes.add_type('image/webp', '.webp')
mimetypes.add_type('image/avif', '.avif')

app = Flask(__name__)

# ============================================
# CONFIGURACIÓN DE SEGURIDAD CRÍTICA
# ============================================

# Detectar entorno de producción (Railway/hosting)
PRODUCTION = (
    (os.getenv('FLASK_ENV') or '').lower() == 'production'
    or (os.getenv('ENV') or '').lower() == 'production'
    or (os.getenv('RAILWAY_ENVIRONMENT') or '').lower() == 'production'
)

# Clave secreta (CRÍTICO): debe ser estable SIEMPRE (sobre todo con múltiples instancias).
# Si SECRET_KEY cambia entre requests/instancias, el usuario "pierde" la sesión y vuelve al login.
#
# Estrategia:
# - Si existe SECRET_KEY, usarla.
# - Si NO existe, derivar una clave estable desde otros secretos ya configurados (MySQL/SendGrid),
#   para evitar el bug de "re-login" repetido por balanceo.
# - Si no hay nada para derivar, en producción fallar (para no desplegar roto).
def _derive_stable_secret_key() -> str:
    candidates = [
        os.getenv('MYSQL_URL', ''),
        os.getenv('MYSQLPASSWORD', ''),
        os.getenv('MYSQL_ROOT_PASSWORD', ''),
        os.getenv('MYSQL_PASSWORD', ''),
        os.getenv('SENDGRID_API_KEY', ''),
        os.getenv('RECAPTCHA_SECRET_KEY', ''),
    ]
    seed = next((c for c in candidates if c), '')
    if not seed:
        return ''
    # 64 hex chars
    return hashlib.sha256(seed.encode('utf-8')).hexdigest()

_secret_key_env = os.getenv('SECRET_KEY', '').strip()
if not _secret_key_env:
    derived = _derive_stable_secret_key()
    if derived:
        _secret_key_env = derived
        print("⚠️ SECRET_KEY no configurada: usando clave derivada estable (recomendado: configurar SECRET_KEY fija).")
    else:
        if PRODUCTION:
            raise RuntimeError(
                "Falta SECRET_KEY en producción y no hay secretos para derivarla. "
                "Configure SECRET_KEY fija en variables de entorno para evitar que las sesiones se invaliden."
            )
        _secret_key_env = secrets.token_hex(32)

app.secret_key = _secret_key_env

# Google reCAPTCHA v2 - Configuración
RECAPTCHA_SITE_KEY = os.getenv('RECAPTCHA_SITE_KEY', '')
RECAPTCHA_SECRET_KEY = os.getenv('RECAPTCHA_SECRET_KEY', '')

# Google Ads / Google tag - conversiones (clic WhatsApp)
GOOGLE_TAG_ID = (os.getenv('GOOGLE_TAG_ID') or 'GT-TWM7D7Q').strip()
GOOGLE_ADS_ID = (os.getenv('GOOGLE_ADS_ID') or 'AW-11017749694').strip()
GOOGLE_ADS_CONVERSION_LABEL = (os.getenv('GOOGLE_ADS_CONVERSION_LABEL') or 'JjDCCIXU140cEL6J1oUp').strip()
GOOGLE_ADS_CONVERSION_SEND_TO = (
    f"{GOOGLE_ADS_ID}/{GOOGLE_ADS_CONVERSION_LABEL}"
    if GOOGLE_ADS_ID and GOOGLE_ADS_CONVERSION_LABEL
    else ''
)
# ID principal para cargar gtag.js (Google tag unificada; si no hay, usa Ads)
GOOGLE_GTAG_LOADER_ID = GOOGLE_TAG_ID or GOOGLE_ADS_ID

# Google Search Console — meta tag (alternativa o complemento a TXT en DNS)
# Valor sin el prefijo "google-site-verification="; solo el token.
GOOGLE_SITE_VERIFICATION = (os.getenv('GOOGLE_SITE_VERIFICATION') or '').strip().strip('"').strip("'")
if GOOGLE_SITE_VERIFICATION.lower().startswith('google-site-verification='):
    GOOGLE_SITE_VERIFICATION = GOOGLE_SITE_VERIFICATION.split('=', 1)[1].strip()

# Link directo "Escribir reseña" (Google Business → Obtener más reseñas)
# g.page funciona en PC y celular; el formato #lrd= de Search falla en móvil.
_DEFAULT_GOOGLE_REVIEW = 'https://g.page/r/CT0IPO_z7UoqEBM/review'
GOOGLE_REVIEW_URL = (os.getenv('GOOGLE_REVIEW_URL') or _DEFAULT_GOOGLE_REVIEW).strip().strip('"').strip("'") or _DEFAULT_GOOGLE_REVIEW

# NAP oficial — debe coincidir con Google Business Profile
SITE_ADDRESS = 'Av. Sabana Larga 123, Santo Domingo Este 11901, República Dominicana'
SITE_PLUS_CODE = 'F4WM+VX Santo Domingo Este, República Dominicana'
# Pin exacto de la ficha "Dra. Shirley Ramirez" en Google Maps
SITE_LAT = '18.4971899'
SITE_LNG = '-69.865084'
SITE_MAPS_PLACE_ID_HEX = '0x8eaf89d14db5e76b:0x2a4aedf3ef3c083d'
SITE_MAPS_CID = str(int('2a4aedf3ef3c083d', 16))  # CID del negocio en Google
SITE_MAPS_QUERY = SITE_PLUS_CODE
# Enlace directo a la ficha (el que envió la doctora)
SITE_MAPS_URL = (
    'https://www.google.com/maps/place/Dra.+Shirley+Ramirez/'
    '@18.4971899,-69.865084,17z/'
    'data=!4m6!3m5!1s0x8eaf89d14db5e76b:0x2a4aedf3ef3c083d'
    '!8m2!3d18.4971899!4d-69.865084!16s%2Fg%2F11jzcl6jxk'
)
# Embed del mismo negocio (CID = pin de la ficha, no un punto genérico)
SITE_MAPS_EMBED_URL = (
    'https://www.google.com/maps?cid='
    + SITE_MAPS_CID
    + '&hl=es&z=17&output=embed'
)
SITE_PHONE_DISPLAY = '(829) 740-5073'
SITE_PHONE_E164 = '+18297405073'


# Pago de consultas desde el extranjero (PayPal.Me de una cuenta personal; sin API de PayPal).
# Los enlaces se configuran en variables de entorno (Railway), por ejemplo:
#   PAYPAL_LINK_INSURANCE=https://paypal.me/USUARIO/35USD
#   PAYPAL_LINK_NO_INSURANCE=https://paypal.me/USUARIO/45USD
def _paypal_link_env(nombre):
    """Lee un enlace de PayPal de la configuración; solo acepta https://paypal.me o https://www.paypal.com."""
    from urllib.parse import urlparse
    valor = (os.getenv(nombre) or '').strip().strip('"').strip("'")
    if not valor:
        return ''
    try:
        u = urlparse(valor)
    except ValueError:
        u = None
    if not u or u.scheme != 'https' or (u.hostname or '').lower() not in (
            'paypal.me', 'www.paypal.me', 'paypal.com', 'www.paypal.com'):
        print(f"⚠️ {nombre} no es un enlace https de PayPal válido; el pago queda desactivado")
        return ''
    return valor


PAYPAL_LINK_INSURANCE = _paypal_link_env('PAYPAL_LINK_INSURANCE')
PAYPAL_LINK_NO_INSURANCE = _paypal_link_env('PAYPAL_LINK_NO_INSURANCE')

# Botones de PayPal con API (Orders v2): la referencia PC-XXXXX viaja como número de factura
# y el sitio confirma el pago al capturarlo. Variables en Railway (nunca en el código):
#   PAYPAL_CLIENT_ID, PAYPAL_CLIENT_SECRET, PAYPAL_MODE = sandbox | live
# En modo sandbox los botones solo se muestran a usuarios del panel (para no cobrar "de mentira"
# a pacientes reales); el resto sigue viendo los enlaces de PayPal de siempre.
PAYPAL_CLIENT_ID = (os.getenv('PAYPAL_CLIENT_ID') or '').strip()
PAYPAL_CLIENT_SECRET = (os.getenv('PAYPAL_CLIENT_SECRET') or '').strip()
PAYPAL_MODE = 'live' if (os.getenv('PAYPAL_MODE') or '').strip().lower() == 'live' else 'sandbox'
PAYPAL_API_BASE = 'https://api-m.paypal.com' if PAYPAL_MODE == 'live' else 'https://api-m.sandbox.paypal.com'
PAYPAL_API_OK = bool(PAYPAL_CLIENT_ID and PAYPAL_CLIENT_SECRET)
PAGO_CONSULTA_OPCIONES = {
    'con-seguro': {'titulo': 'Consulta con seguro', 'monto': '35.00', 'link': PAYPAL_LINK_INSURANCE},
    'sin-seguro': {'titulo': 'Consulta sin seguro', 'monto': '45.00', 'link': PAYPAL_LINK_NO_INSURANCE},
}

# Recordatorios anuales de chequeo (opt-in)
CRON_SECRET = (os.getenv('CRON_SECRET') or '').strip()
ANNUAL_REMINDER_MIN_DAYS = int(os.getenv('ANNUAL_REMINDER_MIN_DAYS', '335'))  # ~11 meses (1.er aviso)
ANNUAL_REMINDER_EXTRA_DAYS = int(os.getenv('ANNUAL_REMINDER_EXTRA_DAYS', '400'))  # ~13 meses (único extra)
ANNUAL_REMINDER_BATCH_LIMIT = int(os.getenv('ANNUAL_REMINDER_BATCH_LIMIT', '40'))
ANNUAL_REMINDER_MAX_PER_CYCLE = 2  # 1.er + 1 extra; luego silencio hasta nueva cita completada
PRE_APPOINTMENT_REMINDER_BATCH_LIMIT = int(os.getenv('PRE_APPOINTMENT_REMINDER_BATCH_LIMIT', '80'))
PRE_APPOINTMENT_REMINDER_STATUS = 'reminder_24h'  # clave en appointment_email_log

# Configuración de seguridad y sesiones
app.config['SESSION_COOKIE_SECURE'] = PRODUCTION  # True en producción
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
# En local/localhost, el navegador rechaza cookies con Domain=.draramirez.com
app.config['SESSION_COOKIE_DOMAIN'] = '.draramirez.com' if PRODUCTION else None
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(hours=8)
app.config['REMEMBER_COOKIE_DURATION'] = timedelta(days=7)
app.config['REMEMBER_COOKIE_SECURE'] = PRODUCTION
app.config['REMEMBER_COOKIE_HTTPONLY'] = True
app.config['REMEMBER_COOKIE_DOMAIN'] = '.draramirez.com' if PRODUCTION else None

# Si está detrás de un proxy/reverse proxy (Railway/Nginx/Cloudflare),
# esto hace que Flask vea correctamente IP/proto/host.
# Sin esto, Flask-Login puede invalidar sesión (session_protection) por cambios de IP.
try:
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
except Exception as _e:
    print(f"⚠️ ProxyFix no disponible o falló: {_e}")

# Idiomas: /en/... y /ht/... usan las mismas rutas (ver i18n_sitio.py)
app.wsgi_app = i18n_sitio.PrefijoIdiomaMiddleware(app.wsgi_app)

# ============================================
# EQUIVALENTES FLASK A SETTINGS TIPO DJANGO
# - SECURE_SSL_REDIRECT
# - PREPEND_WWW
# - ALLOWED_HOSTS
# ============================================
def _env_bool(name: str, default: bool = False) -> bool:
    v = (os.getenv(name) or '').strip().lower()
    if v == '':
        return default
    return v in ('1', 'true', 't', 'yes', 'y', 'on')

# Activar solo en producción (por defecto) para evitar loops en local.
# Si necesitas forzarlo en staging/dev, define explícitamente estas variables.
SECURE_SSL_REDIRECT = _env_bool('SECURE_SSL_REDIRECT', default=PRODUCTION)
# Canónico: con www (www.draramirez.com)
PREPEND_WWW = _env_bool('PREPEND_WWW', default=PRODUCTION)

# Lista de hosts permitidos (equivalente a Django ALLOWED_HOSTS)
_allowed_hosts_env = (os.getenv('ALLOWED_HOSTS') or '').strip()
if _allowed_hosts_env:
    ALLOWED_HOSTS = [h.strip().lower() for h in _allowed_hosts_env.split(',') if h.strip()]
else:
    # Default seguro para este proyecto
    ALLOWED_HOSTS = [
        'draramirez.com',
        'www.draramirez.com',
        'localhost',
        '127.0.0.1',
    ]

PREFERRED_WWW_HOST = os.getenv('PREFERRED_WWW_HOST', 'www.draramirez.com').strip().lower()

def _canonical_base_url() -> str:
    """
    URL base canónica para SEO (sitemap/robots/canonical).
    - En producción: por defecto https://www.draramirez.com
    - En dev: permite sobreescribir con SITE_URL/CANONICAL_BASE_URL
    """
    env = (os.getenv('CANONICAL_BASE_URL') or os.getenv('SITE_URL') or '').strip()
    if env:
        return env.rstrip('/')
    if PRODUCTION:
        host = (PREFERRED_WWW_HOST or 'www.draramirez.com').strip().lower()
        return f"https://{host}".rstrip('/')
    # Local/dev fallback
    return "http://localhost:5000"

def _canonicalize_path(path: str) -> str:
    if not path:
        return "/"
    return path if path.startswith("/") else f"/{path}"

def _request_host_no_port() -> str:
    # ProxyFix ya ajusta request.host, pero dejamos fallback por headers.
    host = (request.headers.get('X-Forwarded-Host') or request.host or '').split(',')[0].strip()
    host = host.split(':')[0].lower()
    return host

def _request_proto() -> str:
    proto = (request.headers.get('X-Forwarded-Proto') or request.scheme or '').split(',')[0].strip().lower()
    return proto

# Desactivar caché de templates para desarrollo
app.config['TEMPLATES_AUTO_RELOAD'] = True
app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 0

# Headers de seguridad
@app.after_request
def security_and_performance_headers(response):
    """CSP (evitar duplicar headers/cache en otros after_request)."""
    # CSP: El sitio usa estilos y scripts inline (templates), por eso se requiere 'unsafe-inline'.
    # Endurecemos lo posible sin romper Bootstrap/FA/CDNs/Google Tag Manager/Maps.
    if not response.headers.get('Content-Security-Policy'):
        response.headers['Content-Security-Policy'] = (
            "default-src 'self'; "
            "base-uri 'self'; "
            "object-src 'none'; "
            "frame-ancestors 'self'; "
            "form-action 'self' https://wa.me https://www.draramirez.com; "
            "script-src 'self' 'unsafe-inline' "
            "https://cdn.jsdelivr.net https://cdnjs.cloudflare.com "
            "https://*.paypal.com https://*.paypalobjects.com "
            "https://*.googletagmanager.com https://www.google.com https://www.gstatic.com "
            "https://www.googleadservices.com https://googleads.g.doubleclick.net; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://cdnjs.cloudflare.com https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com https://cdnjs.cloudflare.com; "
            "img-src 'self' data: https:; "
            # Google Analytics 4 y Google Ads envían datos a varios dominios (analytics.google.com,
            # region1.google-analytics.com, stats.g.doubleclick.net, ad.doubleclick.net…). Si falta
            # alguno, el navegador bloquea el envío y las visitas/conversiones NO se registran.
            "connect-src 'self' https://cdn.jsdelivr.net https://cdnjs.cloudflare.com "
            "https://*.google-analytics.com https://analytics.google.com https://*.analytics.google.com "
            "https://*.googletagmanager.com "
            "https://*.g.doubleclick.net https://ad.doubleclick.net https://www.google.com https://*.google.com "
            "https://googleads.g.doubleclick.net https://www.googleadservices.com https://pagead2.googlesyndication.com "
            "https://*.paypal.com https://*.paypalobjects.com; "
            "frame-src https://*.paypal.com https://*.paypalobjects.com "
            "https://*.googletagmanager.com https://www.google.com https://www.google.com/maps "
            "https://www.google.com/maps/embed https://td.doubleclick.net;"
        )
    return response

# Configuración adicional de sesiones
app.config['SESSION_COOKIE_NAME'] = 'drashirley_session'
app.config['SESSION_REFRESH_EACH_REQUEST'] = True  # Renovar sesión en cada request

# ============================================
# RATE LIMITING Y VALIDACIÓN DE ENTRADA
# ============================================

from collections import defaultdict
from threading import Lock
import time

# Rate limiting simple
request_counts = defaultdict(list)
rate_limit_lock = Lock()

def cleanup_old_rate_limits():
    """Limpiar rate limits antiguos para evitar memory leaks"""
    current_time = time.time()
    with rate_limit_lock:
        # Eliminar entradas completamente vacías después de limpiar
        keys_to_delete = []
        for key in list(request_counts.keys()):
            # Filtrar requests antiguos (más de 10 minutos)
            request_counts[key] = [
                req_time for req_time in request_counts[key]
                if current_time - req_time < 600  # 10 minutos
            ]
            # Si está vacío, marcarlo para eliminación
            if not request_counts[key]:
                keys_to_delete.append(key)
        
        # Eliminar claves vacías
        for key in keys_to_delete:
            del request_counts[key]

def rate_limit(max_requests=10, window=60):
    """Decorador para rate limiting"""
    def decorator(f):
        @functools.wraps(f)
        def wrapper(*args, **kwargs):
            client_ip = request.remote_addr
            current_time = time.time()
            
            with rate_limit_lock:
                # Limpiar requests antiguos
                request_counts[client_ip] = [
                    req_time for req_time in request_counts[client_ip]
                    if current_time - req_time < window
                ]
                
                # Verificar límite
                if len(request_counts[client_ip]) >= max_requests:
                    return jsonify({'error': 'Rate limit exceeded'}), 429
                
                # Agregar request actual
                request_counts[client_ip].append(current_time)
            
            return f(*args, **kwargs)
        return wrapper
    return decorator

def sanitize_input(text):
    """Sanitizar entrada de usuario"""
    if not text:
        return ""
    return escape(str(text).strip())

def validate_email(email):
    """Validar formato de email"""
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    return re.match(pattern, email) is not None

# Configurar Flask-Login
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'
login_manager.login_message = None  # Desactivar mensaje automático para evitar duplicación
login_manager.login_message_category = 'warning'
# IMPORTANTE: "strong" puede forzar logout si cambia la IP (común detrás de proxies/CDNs).
# Usamos "basic" para reducir logouts inesperados sin perder seguridad de cookie.
login_manager.session_protection = 'basic'
login_manager.refresh_view = 'login'  # Vista para refrescar autenticación si expira

# Configuración de compresión Gzip/Brotli para máxima velocidad
if COMPRESS_AVAILABLE:
    app.config['COMPRESS_MIMETYPES'] = [
        'text/html', 'text/css', 'text/xml', 'application/json',
        'application/javascript', 'application/x-javascript', 'text/javascript'
    ]
    app.config['COMPRESS_LEVEL'] = 6  # Balance entre velocidad y compresión
    app.config['COMPRESS_MIN_SIZE'] = 500  # Comprimir archivos > 500 bytes
    Compress(app)
    print("✅ Flask-Compress activado: Compresión Gzip/Brotli habilitada")
else:
    print("⚠️  Flask-Compress no activado: El sitio funcionará sin compresión automática")

# Headers de seguridad y optimización de cache
@app.after_request
def add_security_and_cache_headers(response):
    """Agregar headers de seguridad HTTP y cache optimizado"""
    # En desarrollo/local: evitar cachear HTML para ver cambios al instante
    try:
        if not PRODUCTION and response.content_type and 'text/html' in response.content_type:
            response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
            response.headers['Pragma'] = 'no-cache'
            response.headers['Expires'] = '0'
            return response
    except Exception:
        pass

    # Seguridad
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'SAMEORIGIN'
    response.headers['X-XSS-Protection'] = '1; mode=block'
    if PRODUCTION:
        response.headers['Strict-Transport-Security'] = 'max-age=31536000; includeSubDomains'
    response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
    response.headers['Permissions-Policy'] = 'geolocation=(), microphone=(), camera=()'
    response.headers['X-Permitted-Cross-Domain-Policies'] = 'none'
    response.headers['X-Download-Options'] = 'noopen'

    if SECURITY_MIDDLEWARE_AVAILABLE:
        response = apply_security_middleware_headers(response)
    
    # Cache agresivo para recursos estáticos (máxima velocidad)
    if request.path.startswith('/static/'):
        # Cache de 1 año para CSS, JS, imágenes
        if any(request.path.endswith(ext) for ext in ['.css', '.js', '.jpg', '.jpeg', '.png', '.gif', '.ico', '.svg', '.webp', '.avif', '.woff', '.woff2', '.ttf', '.json']):
            response.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
            # Usar datetime.now(timezone.utc) en lugar de utcnow() (deprecated)
            from datetime import timezone
            response.headers['Expires'] = (datetime.now(timezone.utc) + timedelta(days=365)).strftime('%a, %d %b %Y %H:%M:%S GMT')
        else:
            response.headers['Cache-Control'] = 'public, max-age=86400'  # 1 día para otros
    else:
        # NO cachear páginas que requieren sesión activa (login, admin, facturación)
        if any(request.path.startswith(path) for path in ['/login', '/admin', '/facturacion']):
            response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
            response.headers['Pragma'] = 'no-cache'
            response.headers['Expires'] = '0'
        # Para otras páginas HTML: cache corto con revalidación
        elif response.content_type and 'text/html' in response.content_type:
            response.headers['Cache-Control'] = 'public, max-age=300, must-revalidate'  # 5 minutos
        else:
            response.headers['Cache-Control'] = 'no-cache, must-revalidate'
    
    # ETag para validación eficiente de cache
    if not response.headers.get('ETag') and response.content_type and 'text/html' in response.content_type:
        response.add_etag()
    
    return response

# ============ CONFIGURACIÓN DE EMAIL - RESEND / SENDGRID API ============
# Railway bloquea SMTP; usamos API (Resend preferido, SendGrid como respaldo)

def _clean_env_email(var_name, default=''):
    raw = os.getenv(var_name, default)
    if raw and isinstance(raw, str):
        return raw.strip().strip('"').strip("'")
    return default

# Resend API Key (https://resend.com/api-keys)
RESEND_API_KEY = _clean_env_email('RESEND_API_KEY')

# SendGrid API Key (respaldo)
SENDGRID_API_KEY = _clean_env_email('SENDGRID_API_KEY')

# Email remitente (debe estar verificado en Resend o SendGrid)
EMAIL_FROM = _clean_env_email('EMAIL_FROM', 'info@draramirez.com') or 'info@draramirez.com'

# Email destinatario (donde llegan notificaciones de cita y contacto)
EMAIL_DESTINATARIO = _clean_env_email('EMAIL_DESTINATARIO', 'dra.ramirezr@gmail.com') or 'dra.ramirezr@gmail.com'

# SMTP (Zoho u otros) — alternativa a SendGrid
# Zoho: smtp.zoho.com | TLS 587 | SSL 465 | Autenticación: sí
# Dominio organización: smtppro.zoho.com
def _env_bool_email(name, default=False):
    raw = os.getenv(name, str(default)).strip().lower()
    return raw in ('1', 'true', 'yes', 'on')

raw_email_host = os.getenv('EMAIL_HOST', 'smtp.zoho.com')
EMAIL_HOST = raw_email_host.strip().strip('"').strip("'") if raw_email_host else 'smtp.zoho.com'
EMAIL_PORT = int(os.getenv('EMAIL_PORT', '587'))
EMAIL_USE_TLS = _env_bool_email('EMAIL_USE_TLS', EMAIL_PORT == 587)
EMAIL_USE_SSL = _env_bool_email('EMAIL_USE_SSL', EMAIL_PORT == 465)
raw_email_user = os.getenv('EMAIL_USERNAME', '') or os.getenv('EMAIL_FROM', '')
EMAIL_USERNAME = raw_email_user.strip().strip('"').strip("'") if raw_email_user else EMAIL_FROM
raw_email_pass = os.getenv('EMAIL_PASSWORD', '')
EMAIL_PASSWORD = raw_email_pass.strip().strip('"').strip("'") if raw_email_pass else ''
SMTP_CONFIGURED = bool(EMAIL_HOST and EMAIL_USERNAME and EMAIL_PASSWORD)

# Proveedor de email por API (Resend tiene prioridad)
if RESEND_API_KEY and RESEND_AVAILABLE:
    EMAIL_PROVIDER = 'resend'
    EMAIL_CONFIGURED = True
elif SENDGRID_API_KEY and SENDGRID_AVAILABLE:
    EMAIL_PROVIDER = 'sendgrid'
    EMAIL_CONFIGURED = True
else:
    EMAIL_PROVIDER = None
    EMAIL_CONFIGURED = False

if EMAIL_CONFIGURED:
    print(f"✅ Email configurado con {EMAIL_PROVIDER.upper()} API")
    print(f"   📧 From: {EMAIL_FROM}")
    print(f"   📬 Notificaciones a: {EMAIL_DESTINATARIO}")
    key = RESEND_API_KEY if EMAIL_PROVIDER == 'resend' else SENDGRID_API_KEY
    if key and len(key) > 8:
        print(f"   🔑 API Key: {key[:8]}...{key[-4:]}")
    if EMAIL_PROVIDER == 'resend' and ('@gmail.' in EMAIL_FROM.lower() or '@hotmail.' in EMAIL_FROM.lower() or '@yahoo.' in EMAIL_FROM.lower()):
        print("   ⚠️ EMAIL_FROM no puede ser Gmail/Hotmail con Resend.")
        print("   💡 Usa un correo de tu dominio verificado, ej. info@draramirez.com")
else:
    print("⚠️ Email NO configurado - revisa RESEND_API_KEY o SENDGRID_API_KEY")
if SMTP_CONFIGURED:
    modo = "SSL" if EMAIL_USE_SSL else ("TLS/STARTTLS" if EMAIL_USE_TLS else "sin cifrado extra")
    print(f"✅ SMTP configurado ({EMAIL_HOST}:{EMAIL_PORT}, {modo})")
    print(f"   📧 Usuario SMTP: {EMAIL_USERNAME}")
else:
    print(f"ℹ️ SMTP no configurado (opcional) — {EMAIL_HOST}:{EMAIL_PORT}")

# Función para limpiar comillas de variables de entorno
def clean_env_var(var_name, default=''):
    """Limpiar comillas que Railway puede agregar automáticamente a las variables"""
    original = os.getenv(var_name, default)
    value = original
    if value and isinstance(value, str):
        # Eliminar comillas dobles y simples al inicio y final
        value = value.strip().strip('"').strip("'").strip()
    # DEBUG: mostrar transformación
    if original != value:
        print(f"   🔧 {var_name}: '{original}' → '{value}'")
    return value if value else default

# Configuración de la base de datos (SOLO MYSQL)
print("🔍 DEBUG: Configurando conexión MySQL...")

# Intentar primero con MYSQL_URL (local o de Railway)
mysql_url = os.getenv('MYSQL_URL', '')
print(f"   🔍 RAW MYSQL_URL: '{mysql_url[:50] if mysql_url else 'NO DEFINIDA'}...'")

if mysql_url:
    # Opción 1: Usar MYSQL_URL
    parsed_config = parse_mysql_url(mysql_url)
    
    if parsed_config:
        DATABASE_CONFIG = parsed_config
        DATABASE_TYPE = 'mysql'
        print("✅ Configurado para usar MySQL (usando MYSQL_URL)")
        print(f"   🔌 Conectando a: {DATABASE_CONFIG['host']}")
        print(f"   👤 Usuario: {DATABASE_CONFIG['user']}")
        print(f"   📁 Base de datos: {DATABASE_CONFIG['database']}")
    else:
        print("❌ Error: MYSQL_URL inválida")
        raise Exception("MYSQL_URL no pudo ser parseada")
else:
    # Opción 2: Usar variables individuales (MYSQLHOST, MYSQLUSER, etc.)
    mysqlhost = os.getenv('MYSQLHOST', os.getenv('MYSQL_HOST', ''))
    mysqluser = os.getenv('MYSQLUSER', os.getenv('MYSQL_USER', ''))
    mysqlpassword = os.getenv('MYSQLPASSWORD', os.getenv('MYSQL_ROOT_PASSWORD', os.getenv('MYSQL_PASSWORD', '')))
    mysqldatabase = os.getenv('MYSQLDATABASE', os.getenv('MYSQL_DATABASE', ''))
    
    print(f"   🔍 RAW MYSQLHOST: '{mysqlhost if mysqlhost else 'NO DEFINIDA'}'")
    print(f"   🔍 RAW MYSQLUSER: '{mysqluser if mysqluser else 'NO DEFINIDA'}'")
    print(f"   🔍 RAW MYSQLDATABASE: '{mysqldatabase if mysqldatabase else 'NO DEFINIDA'}'")
    
    if not mysqlhost or not mysqluser or not mysqldatabase:
        print("❌ Error: Variables MySQL incompletas")
        raise Exception("Configura MYSQL_URL o las variables MYSQL_HOST, MYSQL_USER, MYSQL_PASSWORD, MYSQL_DATABASE")
    
    # Limpiar comillas si existen
    mysql_host = clean_env_var('MYSQLHOST', clean_env_var('MYSQL_HOST', ''))
    mysql_user = clean_env_var('MYSQLUSER', clean_env_var('MYSQL_USER', ''))
    mysql_password = clean_env_var('MYSQLPASSWORD', clean_env_var('MYSQL_ROOT_PASSWORD', clean_env_var('MYSQL_PASSWORD', '')))
    mysql_database = clean_env_var('MYSQLDATABASE', clean_env_var('MYSQL_DATABASE', ''))
    
    DATABASE_CONFIG = {
        'host': mysql_host,
        'user': mysql_user,
        'password': mysql_password,
        'database': mysql_database,
        'charset': 'utf8mb4'
    }
    DATABASE_TYPE = 'mysql'
    print("✅ Configurado para usar MySQL (usando variables individuales)")
    print(f"   🔌 Conectando a: {DATABASE_CONFIG['host']}")
    print(f"   👤 Usuario: {DATABASE_CONFIG['user']}")
    print(f"   📁 Base de datos: {DATABASE_CONFIG['database']}")

# Funciones de validación y sanitización
def sanitize_input(text, max_length=500):
    """Sanitizar entrada de texto"""
    if not text:
        return ""
    text = str(text).strip()
    text = re.sub(r'<[^>]*>', '', text)  # Remover tags HTML
    return text[:max_length]

# =========================
# VALIDACIONES DE INTEGRIDAD (FACTURACIÓN)
# =========================
# Permitidos:
# - Nombres: letras (incl. acentos), espacios y punto
# - Servicios / ARS / Centro: letras (incl. acentos), espacios, /, -, .
# - NSS: números y guiones
# - Autorización: alfanumérico y guiones

_RE_NSS = re.compile(r'^[0-9\-]+$')
_RE_AUTORIZACION = re.compile(r'^[A-Z0-9\-]+$')
_RE_NOMBRE = re.compile(r'^[A-ZÁÉÍÓÚÜÑ\s\.\-]+$')
_RE_TEXTO_GENERAL = re.compile(r'^[A-ZÁÉÍÓÚÜÑ\s\.\-/]+$')
_RE_RNC = re.compile(r'^[0-9\-]+$')

def _upper_clean_spaces(value: str) -> str:
    value = (value or '').strip().upper()
    value = re.sub(r'\s+', ' ', value).strip()
    return value

def _validate_or_raise(value: str, pattern: re.Pattern, field_name: str, idx=None, max_len=None, required: bool = True) -> str:
    """Valida y retorna valor (ya limpiado). Lanza ValueError si inválido."""
    v = _upper_clean_spaces(value)
    if max_len is not None and len(v) > max_len:
        prefix = f'Línea {idx}: ' if idx else ''
        raise ValueError(f'{prefix}{field_name} supera el máximo de {max_len} caracteres')
    if not v:
        if not required:
            return ''
        prefix = f'Línea {idx}: ' if idx else ''
        raise ValueError(f'{prefix}{field_name} es obligatorio')
    if not pattern.fullmatch(v):
        prefix = f'Línea {idx}: ' if idx else ''
        raise ValueError(f'{prefix}{field_name} contiene caracteres no permitidos')
    return v

def validate_email(email):
    """Validar formato de email"""
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    return re.match(pattern, email) is not None

def validate_phone(phone):
    """Validar formato de teléfono"""
    phone = re.sub(r'[^\d+]', '', phone)
    return len(phone) >= 10 and len(phone) <= 15

_RE_NOMBRE_CONTACTO = re.compile(r'^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ\s]+$')
_RE_TELEFONO_10 = re.compile(r'^\d{10}$')

def validar_nombre_contacto(name):
    """Nombre de contacto: solo letras y espacios, máximo 60 caracteres."""
    name = re.sub(r'\s+', ' ', (name or '').strip())
    if not name or len(name) > 60:
        return None
    if not _RE_NOMBRE_CONTACTO.fullmatch(name):
        return None
    return name

def validar_telefono_contacto(phone):
    """Teléfono de contacto: exactamente 10 dígitos numéricos."""
    digits = re.sub(r'\D', '', phone or '')
    if not _RE_TELEFONO_10.fullmatch(digits):
        return None
    return digits

def validar_password_segura(password):
    """Validar que la contraseña cumpla con los requisitos de seguridad"""
    errores = []
    
    if len(password) < 8:
        errores.append("Mínimo 8 caracteres")
    
    if not re.search(r'[A-Z]', password):
        errores.append("Al menos una mayúscula")
    
    if not re.search(r'[a-z]', password):
        errores.append("Al menos una minúscula")
    
    if not re.search(r'\d', password):
        errores.append("Al menos un número")
    
    if not re.search(r'[!@#$%^&*(),.?":{}|<>]', password):
        errores.append("Al menos un carácter especial")
    
    return errores

# Filtro personalizado para formatear moneda
@app.template_filter('formato_moneda')
def formato_moneda(valor):
    """Formatear números con coma para miles y punto para decimales
    Ejemplo: 1000.50 -> 1,000.50
    """
    try:
        # Convertir a float si es necesario
        if isinstance(valor, str):
            valor = float(valor)
        # Formatear con 2 decimales, coma para miles y punto para decimales
        return "{:,.2f}".format(float(valor))
    except (ValueError, TypeError):
        return "0.00"

def obtener_fecha_rd():
    """Obtener fecha actual en zona horaria de República Dominicana (UTC-4)"""
    from datetime import datetime, timezone, timedelta
    tz_rd = timezone(timedelta(hours=-4))
    return datetime.now(tz_rd).date()

def _fecha_de_cita(appointment):
    """Fecha (date) de la cita desde appointment_date o emergency_datetime."""
    from datetime import datetime, date
    raw = None
    if isinstance(appointment, dict):
        raw = appointment.get('appointment_date') or appointment.get('emergency_datetime')
    else:
        raw = getattr(appointment, 'appointment_date', None) or getattr(appointment, 'emergency_datetime', None)
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    s = str(raw).strip()
    if not s:
        return None
    # YYYY-MM-DD… o ISO
    try:
        return datetime.fromisoformat(s.replace('Z', '')[:19]).date()
    except ValueError:
        pass
    for fmt, n in (('%Y-%m-%d', 10), ('%d/%m/%Y', 10)):
        try:
            return datetime.strptime(s[:n], fmt).date()
        except ValueError:
            continue
    return None

def puede_marcar_cita_completada(appointment, hoy=None):
    """
    Completada solo si la fecha de hoy (RD) es igual o posterior a la fecha de la cita.
    """
    hoy = hoy or obtener_fecha_rd()
    fecha = _fecha_de_cita(appointment)
    if fecha is None:
        return False, 'La cita no tiene una fecha válida para completarla.'
    if hoy < fecha:
        return False, (
            f'No se puede marcar como completada antes del día de la cita '
            f'({fecha.strftime("%d/%m/%Y")}).'
        )
    return True, None

FECHA_MIN_CONSULTA_DIAS = 45
CITA_FECHA_MAX_DIAS = 30

def fecha_minima_consulta_rd(hoy_rd=None):
    """Fecha mínima permitida para consulta: hoy (RD) menos 45 días."""
    from datetime import timedelta
    if hoy_rd is None:
        hoy_rd = obtener_fecha_rd()
    return hoy_rd - timedelta(days=FECHA_MIN_CONSULTA_DIAS)

def fecha_maxima_cita_rd(hoy_rd=None):
    """Fecha máxima para solicitar cita: hoy (RD) más 30 días."""
    from datetime import timedelta
    if hoy_rd is None:
        hoy_rd = obtener_fecha_rd()
    return hoy_rd + timedelta(days=CITA_FECHA_MAX_DIAS)

# weekday Python: 0=Lunes … 6=Domingo
DIAS_SEMANA_ES = {
    0: 'Lunes',
    1: 'Martes',
    2: 'Miércoles',
    3: 'Jueves',
    4: 'Viernes',
    5: 'Sábado',
    6: 'Domingo',
}
# Defaults actuales del consultorio (antes estaban hardcodeados)
_DEFAULT_WEEKLY_SCHEDULE = [
    # (day_of_week, enabled, start, end, slot_minutes)
    (0, 0, '09:00', '17:00', 30),
    (1, 1, '13:00', '18:00', 30),  # Martes
    (2, 0, '09:00', '17:00', 30),
    (3, 1, '08:00', '13:00', 30),  # Jueves
    (4, 0, '09:00', '17:00', 30),
    (5, 0, '09:00', '13:00', 30),
    (6, 0, '09:00', '13:00', 30),
]

def _ensure_appointment_weekly_schedule():
    """Crea y siembra horario semanal de citas (día + rango de horas)."""
    conn = get_db_connection()
    try:
        conn.execute('''
            CREATE TABLE IF NOT EXISTS appointment_weekly_schedule (
                day_of_week TINYINT NOT NULL,
                enabled TINYINT(1) NOT NULL DEFAULT 0,
                start_time VARCHAR(5) NOT NULL DEFAULT '09:00',
                end_time VARCHAR(5) NOT NULL DEFAULT '17:00',
                slot_minutes INT NOT NULL DEFAULT 30,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                PRIMARY KEY (day_of_week)
            )
        ''')
        for day, enabled, start, end, slot in _DEFAULT_WEEKLY_SCHEDULE:
            conn.execute('''
                INSERT IGNORE INTO appointment_weekly_schedule
                    (day_of_week, enabled, start_time, end_time, slot_minutes)
                VALUES (%s, %s, %s, %s, %s)
            ''', (day, enabled, start, end, slot))
        conn.commit()
    except Exception as e:
        print(f"⚠️ No se pudo preparar appointment_weekly_schedule: {e}")
    finally:
        conn.close()

def obtener_horario_semanal_citas():
    """Lista de 7 filas del horario semanal (orden Lun→Dom)."""
    _ensure_appointment_weekly_schedule()
    conn = get_db_connection()
    try:
        rows = conn.execute('''
            SELECT day_of_week, enabled, start_time, end_time, slot_minutes
            FROM appointment_weekly_schedule
            ORDER BY day_of_week ASC
        ''').fetchall()
        by_day = {int(r['day_of_week']): r for r in (rows or [])}
        result = []
        for day in range(7):
            r = by_day.get(day) or {
                'day_of_week': day,
                'enabled': 0,
                'start_time': '09:00',
                'end_time': '17:00',
                'slot_minutes': 30,
            }
            result.append({
                'day_of_week': day,
                'nombre': DIAS_SEMANA_ES[day],
                'enabled': bool(int(r.get('enabled') or 0)),
                'start_time': (r.get('start_time') or '09:00')[:5],
                'end_time': (r.get('end_time') or '17:00')[:5],
                'slot_minutes': int(r.get('slot_minutes') or 30),
                # JS Date.getDay(): Dom=0 … Sáb=6
                'js_day': (day + 1) % 7,
            })
        return result
    finally:
        conn.close()

def generar_slots_horario(start_hm, end_hm, slot_minutes=30):
    """Genera HH:MM desde start hasta end inclusive, cada N minutos."""
    from datetime import datetime, timedelta
    try:
        start = datetime.strptime((start_hm or '')[:5], '%H:%M')
        end = datetime.strptime((end_hm or '')[:5], '%H:%M')
        step = max(5, int(slot_minutes or 30))
    except Exception:
        return []
    if end < start:
        return []
    out = []
    cur = start
    guard = 0
    while cur <= end and guard < 200:
        out.append(cur.strftime('%H:%M'))
        cur += timedelta(minutes=step)
        guard += 1
    return out

def horario_del_dia(day_of_week):
    """Fila de horario para un weekday Python, o None si no existe."""
    for row in obtener_horario_semanal_citas():
        if row['day_of_week'] == int(day_of_week):
            return row
    return None

def dias_habiles_js():
    """Días habilitados en índice JS (getDay)."""
    return [r['js_day'] for r in obtener_horario_semanal_citas() if r['enabled']]


# ---------------------------------------------------------------------------
# Días bloqueados: fechas concretas en que la doctora no atiende (congreso,
# viaje, feriado…). Mandan sobre el horario semanal en el formulario, Sofía,
# la API de horarios y el reagendar del panel.
# ---------------------------------------------------------------------------
_TABLA_BLOQUEOS_LISTA = {'ok': False}
BLOQUEO_MAX_DIAS = 90


def _ensure_appointment_blocked_dates():
    if _TABLA_BLOQUEOS_LISTA['ok']:
        return
    conn = get_db_connection()
    try:
        conn.execute('''
            CREATE TABLE IF NOT EXISTS appointment_blocked_dates (
                id INT AUTO_INCREMENT PRIMARY KEY,
                fecha_inicio DATE NOT NULL,
                fecha_fin DATE NOT NULL,
                motivo VARCHAR(150) NULL,
                creado_por VARCHAR(255) NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_bloqueo_fin (fecha_fin)
            )
        ''')
        conn.commit()
        _TABLA_BLOQUEOS_LISTA['ok'] = True
    except Exception as e:
        print(f"⚠️ No se pudo preparar appointment_blocked_dates: {e}")
    finally:
        conn.close()


def _a_fecha(val):
    """DATE/datetime/str de MySQL → date (o None)."""
    from datetime import date as _date, datetime as _dt
    if isinstance(val, _dt):
        return val.date()
    if isinstance(val, _date):
        return val
    try:
        return _date.fromisoformat(str(val)[:10])
    except Exception:
        return None


def obtener_bloqueos(desde=None, hasta=None):
    """Bloqueos que tocan [desde, hasta] (por defecto: de hoy en adelante), ordenados por fecha."""
    _ensure_appointment_blocked_dates()
    desde = desde or obtener_fecha_rd()
    conn = get_db_connection()
    try:
        if hasta:
            rows = conn.execute(
                'SELECT id, fecha_inicio, fecha_fin, motivo FROM appointment_blocked_dates '
                'WHERE fecha_fin >= %s AND fecha_inicio <= %s ORDER BY fecha_inicio ASC',
                (desde.isoformat(), hasta.isoformat()),
            ).fetchall() or []
        else:
            rows = conn.execute(
                'SELECT id, fecha_inicio, fecha_fin, motivo FROM appointment_blocked_dates '
                'WHERE fecha_fin >= %s ORDER BY fecha_inicio ASC',
                (desde.isoformat(),),
            ).fetchall() or []
    except Exception as e:
        print(f"⚠️ obtener_bloqueos: {e}")
        rows = []
    finally:
        conn.close()
    out = []
    for r in rows:
        ini, fin = _a_fecha(r.get('fecha_inicio')), _a_fecha(r.get('fecha_fin'))
        if ini and fin:
            out.append({'id': int(r['id']), 'inicio': ini, 'fin': fin, 'motivo': (r.get('motivo') or '').strip()})
    return out


def fechas_bloqueadas(desde, hasta):
    """Conjunto de date bloqueadas entre desde y hasta (inclusive)."""
    from datetime import timedelta as _td
    dias = set()
    for b in obtener_bloqueos(desde, hasta):
        d = max(b['inicio'], desde)
        fin = min(b['fin'], hasta)
        while d <= fin:
            dias.add(d)
            d += _td(days=1)
    return dias


def fecha_bloqueada(d):
    d = _a_fecha(d)
    return bool(d) and d in fechas_bloqueadas(d, d)


def _fecha_larga_es(d):
    """'martes 22 de diciembre' (para Sofía y el panel)."""
    meses = ('enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto',
             'septiembre', 'octubre', 'noviembre', 'diciembre')
    return f"{DIAS_SEMANA_ES.get(d.weekday(), '').lower()} {d.day} de {meses[d.month - 1]}".strip()

_SCHEMA_DAY_OF_WEEK = (
    'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday',
)

def hint_texto_desde_horario_rows(rows):
    """Texto corto de días habilitados a partir de filas de obtener_horario_semanal_citas()."""
    activos = [r for r in rows if r.get('enabled')]
    if not activos:
        return _t('Por ahora no hay días disponibles para agendar en línea.')
    partes = []
    for r in activos:
        partes.append(f"{_t(r['nombre'])} {r['start_time']}–{r['end_time']}")
    return _t('Disponible: {dias}.', dias='; '.join(partes))

def opening_hours_spec_desde_horario_rows(rows):
    """OpeningHoursSpecification para JSON-LD (solo días habilitados)."""
    specs = []
    for r in rows:
        if not r.get('enabled'):
            continue
        dow = int(r['day_of_week'])
        if dow < 0 or dow > 6:
            continue
        specs.append({
            '@type': 'OpeningHoursSpecification',
            'dayOfWeek': _SCHEMA_DAY_OF_WEEK[dow],
            'opens': r['start_time'],
            'closes': r['end_time'],
        })
    return specs

def preparar_horario_landing_seo():
    """Una consulta a appointment_weekly_schedule: hint visible + spec JSON-LD para la landing SEO."""
    try:
        rows = obtener_horario_semanal_citas()
    except Exception:
        app.logger.exception('preparar_horario_landing_seo: error al obtener horario semanal')
        return None, []
    return hint_texto_desde_horario_rows(rows), opening_hours_spec_desde_horario_rows(rows)

def texto_hint_dias_habiles():
    """Texto corto para el formulario público."""
    try:
        rows = obtener_horario_semanal_citas()
    except Exception as e:
        print(f"⚠️ texto_hint_dias_habiles: {e}")
        return None
    return hint_texto_desde_horario_rows(rows)

def construir_opening_hours_schema_spec(rows=None):
    """Lista OpeningHoursSpecification para JSON-LD (solo días habilitados en appointment_weekly_schedule)."""
    if rows is not None:
        return opening_hours_spec_desde_horario_rows(rows)
    try:
        rows = obtener_horario_semanal_citas()
    except Exception as e:
        print(f"⚠️ construir_opening_hours_schema_spec: {e}")
        return []
    return opening_hours_spec_desde_horario_rows(rows)

def normalizar_estado_facturacion(estado_raw):
    """Normaliza el filtro de estado a 'pendiente' o 'facturado'."""
    estado = (estado_raw or 'pendiente').strip().lower()
    if estado in ('facturado', 'facturadas', 'facturada'):
        return 'facturado'
    return 'pendiente'

def consultar_pacientes_facturacion(conn, estado, medico_id=None, ars_id=None, user_email=None, filtrar_por_usuario=False):
    """Consulta pacientes pendientes o facturados con filtros opcionales."""
    estado = normalizar_estado_facturacion(estado)
    if estado == 'pendiente':
        query = '''
            SELECT fd.*, m.nombre as medico_nombre, a.nombre_ars,
                   COALESCE(p.nombre, fd.nombre_paciente) as paciente_nombre_completo
            FROM facturas_detalle fd
            LEFT JOIN medicos m ON fd.medico_consulta = m.id
            JOIN ars a ON fd.ars_id = a.id
            LEFT JOIN pacientes p ON fd.paciente_id = p.id
            WHERE fd.estado = %s AND fd.activo = 1
        '''
    else:
        query = '''
            SELECT fd.*, m.nombre as medico_nombre, a.nombre_ars,
                   COALESCE(p.nombre, fd.nombre_paciente) as paciente_nombre_completo
            FROM facturas_detalle fd
            LEFT JOIN medicos m ON fd.medico_id = m.id
            JOIN ars a ON fd.ars_id = a.id
            LEFT JOIN pacientes p ON fd.paciente_id = p.id
            WHERE fd.estado = %s AND fd.activo = 1
        '''
    params = [estado]

    if filtrar_por_usuario and user_email:
        query += ' AND m.email = %s'
        params.append(user_email)

    if medico_id:
        if estado == 'pendiente':
            query += ' AND fd.medico_consulta = %s'
        else:
            query += ' AND fd.medico_id = %s'
        params.append(medico_id)

    if ars_id:
        query += ' AND fd.ars_id = %s'
        params.append(ars_id)

    query += ' ORDER BY fd.created_at DESC'
    return conn.execute(query, params).fetchall(), estado

def formato_fecha_pdf(fecha):
    """Formatear fecha a dd/mm/yyyy para PDFs
    
    Args:
        fecha: String, date o datetime
        
    Returns:
        String en formato dd/mm/yyyy
    """
    if not fecha:
        return ''
    
    try:
        # Si es string
        if isinstance(fecha, str):
            # Intentar parsear yyyy-mm-dd
            try:
                fecha_obj = datetime.strptime(fecha, '%Y-%m-%d')
                return fecha_obj.strftime('%d/%m/%Y')
            except:
                # Intentar otros formatos
                for fmt in ['%Y-%m-%d %H:%M:%S', '%d/%m/%Y']:
                    try:
                        fecha_obj = datetime.strptime(fecha, fmt)
                        return fecha_obj.strftime('%d/%m/%Y')
                    except:
                        continue
                return str(fecha)
        
        # Si es objeto datetime o date
        elif hasattr(fecha, 'strftime'):
            return fecha.strftime('%d/%m/%Y')
        
        return str(fecha)
    except:
        return str(fecha) if fecha else ''

# Filtro personalizado para obtener el nombre del día de la semana en español
@app.template_filter('nombre_dia')
def nombre_dia(fecha_str):
    """Convertir fecha a nombre del día en español
    Ejemplo: '2025-10-30' -> 'Jueves'
    """
    try:
        # Mapeo de días en español
        dias_espanol = {
            0: 'Lunes',
            1: 'Martes',
            2: 'Miércoles',
            3: 'Jueves',
            4: 'Viernes',
            5: 'Sábado',
            6: 'Domingo'
        }
        
        # Convertir string a datetime
        if isinstance(fecha_str, str):
            fecha = datetime.strptime(fecha_str, '%Y-%m-%d')
        else:
            fecha = fecha_str
        
        # Obtener número del día (0=Lunes, 6=Domingo)
        dia_numero = fecha.weekday()
        
        # Retornar nombre en español
        return dias_espanol.get(dia_numero, '')
    except (ValueError, TypeError, AttributeError):
        return ''

# ============================================
# FUNCIONES DE GOOGLE reCAPTCHA
# ============================================

def verificar_recaptcha(response_token):
    """
    Verificar el token de reCAPTCHA v3 con Google
    Retorna True si es válido y el score >= 0.5, False si no
    """
    if not RECAPTCHA_SECRET_KEY or not response_token:
        return False
    
    import requests
    
    try:
        # Hacer petición a Google para verificar el token
        verify_url = 'https://www.google.com/recaptcha/api/siteverify'
        data = {
            'secret': RECAPTCHA_SECRET_KEY,
            'response': response_token
        }
        
        response = requests.post(verify_url, data=data, timeout=5)
        result = response.json()
        
        print(f"🔐 reCAPTCHA v3 Response: {result}")
        
        # Para reCAPTCHA v3, verificar success y score
        if result.get('success'):
            score = result.get('score', 0)
            print(f"   Score: {score} | Action: {result.get('action')}")
            # 1.0 = muy probablemente humano, 0.0 = muy probablemente bot.
            # 0.3: con 0.5 se quedaban fuera pacientes reales desde el celular.
            return score >= 0.3
        else:
            print(f"   Error codes: {result.get('error-codes', [])}")
            return False
            
    except Exception as e:
        print(f"❌ Error al verificar reCAPTCHA: {e}")
        return False

def _telefono_para_mostrar():
    """(829) 740-5073 en español; con +1 en inglés y kreyòl (quien lo lee suele estar fuera del país)."""
    try:
        return SITE_PHONE_DISPLAY if _idioma_interfaz() == 'es' else '+1 ' + SITE_PHONE_DISPLAY
    except RuntimeError:   # fuera de una petición
        return SITE_PHONE_DISPLAY


@app.context_processor
def inject_recaptcha():
    """Variables globales para templates (reCAPTCHA, Google Ads, Search Console)."""
    return {
        'RECAPTCHA_SITE_KEY': RECAPTCHA_SITE_KEY,
        'google_tag_id': GOOGLE_TAG_ID,
        'google_ads_id': GOOGLE_ADS_ID,
        'google_gtag_loader_id': GOOGLE_GTAG_LOADER_ID,
        'google_ads_conversion_send_to': GOOGLE_ADS_CONVERSION_SEND_TO,
        'google_site_verification': GOOGLE_SITE_VERIFICATION,
        'google_review_url': GOOGLE_REVIEW_URL,
        'site_address': SITE_ADDRESS,
        'site_plus_code': SITE_PLUS_CODE,
        'site_phone_display': _telefono_para_mostrar(),
        'site_maps_url': SITE_MAPS_URL,
        'site_maps_embed_url': SITE_MAPS_EMBED_URL,
        'site_lat': SITE_LAT,
        'site_lng': SITE_LNG,
        'chatbot_ia': chatbot_sofia.disponible(),
        'hay_articulos': _hay_articulos_publicados(),
        'ars_aceptadas': contenido_sitio.ARS_ACEPTADAS,
    }


# ==================== IDIOMAS (español / English / Kreyòl) ====================
# Páginas que ya estaban escritas en kreyòl antes del selector de idioma: su menú y pie salen en kreyòl.
_ENDPOINTS_SOLO_KREYOL = ('seo_jinekolojis_santo_domingo', 'pagar_consulta_ht')


def idioma_actual():
    """Idioma pedido en la dirección: 'es' (sin prefijo), 'en' (/en/...) o 'ht' (/ht/...)."""
    try:
        return request.environ.get('sitio.idioma') or i18n_sitio.IDIOMA_DEFECTO
    except RuntimeError:
        return i18n_sitio.IDIOMA_DEFECTO


def _idioma_interfaz():
    """Idioma del menú, pie y textos comunes."""
    if request.endpoint in _ENDPOINTS_SOLO_KREYOL:
        return 'ht'
    return idioma_actual()


def _t(texto, **valores):
    """Traduce un texto escrito en Python (mensajes flash, avisos) al idioma de la visita."""
    try:
        idioma = _idioma_interfaz()
    except RuntimeError:          # fuera de una visita (tareas, correos programados): español
        idioma = i18n_sitio.IDIOMA_DEFECTO
    return i18n_sitio.traducir(texto, idioma, **valores)


def _N(texto):
    """Marca un texto para el catálogo de traducciones; se traduce más tarde con _t(variable)."""
    return texto


# Nombres de los días (vienen de DIAS_SEMANA_ES y se traducen con _t al mostrarlos)
_DIAS_PARA_TRADUCIR = (_N('Lunes'), _N('Martes'), _N('Miércoles'), _N('Jueves'), _N('Viernes'),
                       _N('Sábado'), _N('Domingo'))


def _fecha_corta(d):
    """Fecha para el formulario: 15/12/2026 (español y kreyòl) o Dec 15, 2026 (inglés)."""
    if idioma_actual() == 'en':
        meses = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')
        return f'{meses[d.month - 1]} {d.day}, {d.year}'
    return d.strftime('%d/%m/%Y')


# Páginas en español que ya tenían su propia dirección en kreyòl (de antes del selector de idioma)
_PAR_KREYOL = {'pagar_consulta': 'pagar_consulta_ht',
               'seo_ginecologa_santo_domingo': 'seo_jinekolojis_santo_domingo'}
_PAR_ESPANOL = {v: k for k, v in _PAR_KREYOL.items()}


def _ruta_sin_idioma(endpoint, **values):
    """Dirección de una página sin el prefijo /en o /ht de la visita actual
    (enlaces de correos a la doctora, canónicas de páginas que solo existen en español)."""
    url = _url_for_flask(endpoint, **values)
    try:
        raiz = request.script_root or ''
    except RuntimeError:   # fuera de una petición no hay prefijo
        return url
    return url[len(raiz):] if raiz and url.startswith(raiz + '/') else url


def _url_misma_pagina(idioma):
    """La página actual en otro idioma (para el selector y las etiquetas hreflang)."""
    ep = request.endpoint
    if ep in _PAR_KREYOL or ep in _PAR_ESPANOL:
        ep_es = _PAR_ESPANOL.get(ep, ep)
        if idioma == 'ht':
            return _ruta_sin_idioma(_PAR_KREYOL[ep_es])
        ruta = _ruta_sin_idioma(ep_es)
    else:
        ruta = request.path or '/'
    prefijo = '' if idioma == i18n_sitio.IDIOMA_DEFECTO else '/' + idioma
    return prefijo + ruta


_url_for_flask = url_for


def _url_for_sitio(endpoint, **values):
    """url_for de las plantillas: los archivos estáticos no llevan /en ni /ht (mismo caché para todos)."""
    url = _url_for_flask(endpoint, **values)
    if endpoint == 'static' and not values.get('_external'):
        raiz = request.script_root or ''
        if raiz and url.startswith(raiz + '/'):
            url = url[len(raiz):]
    return url


app.jinja_env.globals['url_for'] = _url_for_sitio


@app.context_processor
def inject_idioma():
    ui = _idioma_interfaz()
    traducida = request.endpoint in i18n_sitio.PAGINAS_TRADUCIDAS

    def _(texto, **valores):
        return i18n_sitio.traducir(texto, ui, **valores)

    return {
        '_': _,
        'idioma': idioma_actual(),
        'ui_lang': ui,
        'pagina_traducida': traducida,
        'idiomas_sitio': [(c, i18n_sitio.NOMBRES[c]) for c in i18n_sitio.IDIOMAS],
        'url_idioma': _url_misma_pagina,
        'url_sin_idioma': _ruta_sin_idioma,   # páginas que solo existen en un idioma (p. ej. /peye-konsiltasyon)
        'og_locale': i18n_sitio.OG_LOCALE.get(ui, 'es_DO'),
        # Dirección canónica: en idiomas sin traducir apunta a la versión en español
        'url_canonica': 'https://www.draramirez.com' + (
            (request.script_root or '') if traducida else '') + (request.path or '/'),
    }

# Filtro personalizado para formatear fechas a dd/mm/yyyy
@app.template_filter('fecha_es')
def fecha_es_filter(fecha):
    """Convertir fecha a formato dd/mm/yyyy (español)"""
    if not fecha:
        return ''
    
    try:
        # Si es string
        if isinstance(fecha, str):
            # Intentar parsear diferentes formatos
            for fmt in ['%Y-%m-%d', '%Y-%m-%d %H:%M:%S', '%d/%m/%Y']:
                try:
                    fecha_obj = datetime.strptime(fecha, fmt)
                    return fecha_obj.strftime('%d/%m/%Y')
                except:
                    continue
            return fecha  # Si no se puede convertir, devolver original
        
        # Si es objeto datetime o date
        elif hasattr(fecha, 'strftime'):
            return fecha.strftime('%d/%m/%Y')
        
        return str(fecha)
    except:
        return str(fecha) if fecha else ''


def _normalizar_hora_cita_hhmm(val):
    """TIME/timedelta/str → HH:MM (MySQL suele devolver timedelta)."""
    from datetime import timedelta, time as time_cls
    if val is None:
        return ''
    if isinstance(val, timedelta):
        total = int(val.total_seconds())
        if total < 0:
            return ''
        hh, rem = divmod(total, 3600)
        return f'{hh:02d}:{(rem // 60):02d}'
    if isinstance(val, time_cls):
        return val.strftime('%H:%M')
    s = str(val).strip()
    if len(s) >= 5 and s[2] == ':':
        return s[:5]
    return s


def _normalizar_fecha_cita_iso(val):
    """date/datetime/str → YYYY-MM-DD para inputs type=date."""
    if not val:
        return ''
    if hasattr(val, 'strftime'):
        return val.strftime('%Y-%m-%d')
    s = str(val).strip()
    return s[:10] if len(s) >= 10 else s


@app.template_filter('hora_hhmm')
def hora_hhmm_filter(val):
    return _normalizar_hora_cita_hhmm(val)


@app.template_filter('fecha_iso')
def fecha_iso_filter(val):
    return _normalizar_fecha_cita_iso(val)

# Modelo de Usuario para Flask-Login
class User(UserMixin):
    def __init__(self, id, nombre, email, perfil):
        self.id = id
        self.nombre = nombre
        self.email = email
        self.perfil = perfil

@login_manager.user_loader
def load_user(user_id):
    """Cargar usuario desde la base de datos"""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        # Verificar que el usuario existe Y está activo (MySQL)
        cursor.execute('SELECT id, nombre, email, perfil, activo, password_temporal FROM usuarios WHERE id = %s AND activo = 1', (user_id,))
        user_data = cursor.fetchone()
        conn.close()
        
        if user_data:
            # Si tiene password_temporal=1, significa que su contraseña fue cambiada
            # y debe cambiarla en su próxima petición
            user = User(
                id=user_data['id'], 
                nombre=user_data['nombre'], 
                email=user_data['email'], 
                perfil=user_data['perfil']
            )
            # Guardar flag para verificar en cada petición
            user.password_temporal = user_data.get('password_temporal', 0)
            return user
        return None
    except Exception as e:
        print(f"Error en load_user: {e}")
        return None

@app.before_request
def check_password_temporal():
    """
    Verificar si el usuario tiene contraseña temporal y forzar cambio
    """
    # Seguridad/SEO: redirección canónica (HTTPS + sin www) + ALLOWED_HOSTS
    req_host = _request_host_no_port()
    if PRODUCTION:
        proto = _request_proto()
        path = (request.script_root or '') + (request.path or '/')   # conserva /en o /ht
        qs = request.query_string.decode('utf-8', errors='ignore') if request.query_string else ''
        path_qs = f"{path}?{qs}" if qs else path

        # CANÓNICO: https://www.draramirez.com + 301 manteniendo ruta + querystring
        canonical_host = (os.getenv('CANONICAL_HOST') or 'www.draramirez.com').strip().lower()
        # Evitar contenido duplicado por dominio público de Railway
        if req_host and req_host.endswith('.up.railway.app') and canonical_host:
            code = 301 if request.method in ('GET', 'HEAD') else 308
            return redirect(f"https://{canonical_host}{path_qs}", code=code)
        # Quitar no-www -> www (cuando el root llegue al app, p.ej. en staging)
        if req_host == 'draramirez.com' and canonical_host:
            code = 301 if request.method in ('GET', 'HEAD') else 308
            return redirect(f"https://{canonical_host}{path_qs}", code=code)
        # Si se mantiene PREPEND_WWW por env (por alguna razón), respetarlo.
        if PREPEND_WWW and req_host == 'draramirez.com' and PREFERRED_WWW_HOST:
            code = 301 if request.method in ('GET', 'HEAD') else 308
            scheme = 'https' if (SECURE_SSL_REDIRECT or proto == 'https') else (proto or 'http')
            return redirect(f"{scheme}://{PREFERRED_WWW_HOST}{path_qs}", code=code)

        # Forzar HTTPS (si aplica)
        if SECURE_SSL_REDIRECT and proto and proto != 'https':
            code = 301 if request.method in ('GET', 'HEAD') else 308
            target_host = canonical_host if canonical_host else req_host
            return redirect(f"https://{target_host}{path_qs}", code=code)

    # Validar host permitido (después de posibles redirects canónicos)
    if req_host and (req_host not in ALLOWED_HOSTS):
        return ("Host no permitido", 400)
    
    # Verificar contraseña temporal (solo para usuarios autenticados)
    if current_user.is_authenticated:
        # Excluir rutas de cambio de contraseña y logout para evitar loops
        if request.endpoint not in ['cambiar_password_obligatorio', 'logout', 'static']:
            # Verificar si tiene password_temporal
            if hasattr(current_user, 'password_temporal') and current_user.password_temporal:
                # Redirigir a cambio de contraseña obligatorio
                from flask import session
                session['cambio_password_usuario_id'] = current_user.id
                session['cambio_password_email'] = current_user.email
                return redirect(url_for('cambiar_password_obligatorio'))


# ==================== MIGRACIONES LIGERAS (PRODUCCIÓN / GUNICORN) ====================
# Nota: En producción el servidor puede iniciarse sin ejecutar el bloque __main__,
# por lo que estas migraciones aseguran columnas críticas al primer request.
_FACTURACION_SCHEMA_READY = False


def _alinear_ncf_ecf_con_ars(conn) -> None:
    """
    Crea/activa solo los dos e-CF que usa el consultorio (E31 crédito fiscal, E45 gubernamental)
    copiando secuencia del NCF B01/B15, y reasigna las ARS que ya tenían NCF.
    """
    def _one(sql, params=None):
        return conn.execute(sql, params or ()).fetchone()

    def _upsert_ecf(*, prefijo, tipo, fuente_prefijos, fuente_tipo_like):
        placeholders = ','.join(['%s'] * len(fuente_prefijos))
        fuente = _one(
            f'''SELECT * FROM ncf
                WHERE activo = 1 AND UPPER(prefijo) IN ({placeholders})
                ORDER BY id LIMIT 1''',
            tuple(p.upper() for p in fuente_prefijos),
        )
        if not fuente:
            fuente = _one(
                'SELECT * FROM ncf WHERE UPPER(tipo) LIKE %s ORDER BY activo DESC, id LIMIT 1',
                (fuente_tipo_like,),
            )
        existing = _one(
            'SELECT * FROM ncf WHERE UPPER(prefijo) = %s ORDER BY activo DESC, id LIMIT 1',
            (prefijo,),
        )
        ultimo = int(existing['ultimo_numero'] or 0) if existing else 0
        if fuente:
            ultimo = max(ultimo, int(fuente['ultimo_numero'] or 0))
        fecha_fin = None
        if existing and existing.get('fecha_fin'):
            fecha_fin = existing['fecha_fin']
        elif fuente and fuente.get('fecha_fin'):
            fecha_fin = fuente['fecha_fin']
        if existing:
            conn.execute(
                '''UPDATE ncf SET tipo = %s, prefijo = %s, tamaño = 10,
                          ultimo_numero = %s, fecha_fin = %s, activo = 1
                   WHERE id = %s''',
                (tipo, prefijo, ultimo, fecha_fin, existing['id']),
            )
            return existing['id']
        conn.execute(
            '''INSERT INTO ncf (tipo, prefijo, tamaño, ultimo_numero, fecha_fin, activo)
               VALUES (%s, %s, 10, %s, %s, 1)''',
            (tipo, prefijo, ultimo, fecha_fin),
        )
        return conn.lastrowid

    fiscal_id = _upsert_ecf(
        prefijo='E31',
        tipo='CREDITO FISCAL',
        fuente_prefijos=('B01', 'E31'),
        fuente_tipo_like='%FISCAL%',
    )
    gov_id = _upsert_ecf(
        prefijo='E45',
        tipo='GUBERNAMENTAL',
        fuente_prefijos=('B15', 'B14', 'E45'),
        fuente_tipo_like='%GUBERNAMENTAL%',
    )
    if not fiscal_id or not gov_id:
        return

    # Papel B01/B15 ya copiado a e-CF: dejar solo los dos electrónicos activos.
    conn.execute(
        '''UPDATE ncf SET activo = 0
           WHERE activo = 1 AND id NOT IN (%s, %s)
             AND UPPER(prefijo) IN ('B01', 'B14', 'B15')''',
        (fiscal_id, gov_id),
    )

    ars_rows = conn.execute(
        'SELECT id, nombre_ars, ncf_id_default FROM ars WHERE activo = 1 AND ncf_id_default IS NOT NULL'
    ).fetchall()
    if not ars_rows:
        return
    ncf_by_id = {}
    for row in conn.execute('SELECT id, tipo, prefijo FROM ncf').fetchall():
        ncf_by_id[row['id']] = row
    for ars in ars_rows:
        nombre = (ars.get('nombre_ars') or '').upper()
        actual = ncf_by_id.get(ars.get('ncf_id_default')) or {}
        tipo = (actual.get('tipo') or '').upper()
        pref = (actual.get('prefijo') or '').upper()
        usar_gov = (
            'SENASA' in nombre
            or 'GUBERNAMENTAL' in tipo
            or pref in ('B15', 'B14', 'E45')
        )
        nuevo = gov_id if usar_gov else fiscal_id
        if nuevo and nuevo != ars.get('ncf_id_default'):
            conn.execute(
                'UPDATE ars SET ncf_id_default = %s WHERE id = %s',
                (nuevo, ars['id']),
            )
    print(f"✅ NCF e-CF alineados: E31 id={fiscal_id}, E45 id={gov_id}; ARS relacionadas actualizadas")


def _ensure_ncf_notas_credito(conn) -> None:
    """Secuencias B04 (papel) y E34 (e-CF) para notas de crédito; idempotente."""

    def _upsert(*, prefijo, tipo, fuente_prefijos):
        existing = conn.execute(
            'SELECT * FROM ncf WHERE UPPER(prefijo) = %s ORDER BY activo DESC, id LIMIT 1',
            (prefijo.upper(),),
        ).fetchone()
        tam = 10
        fecha_fin = None
        ultimo = int(existing['ultimo_numero'] or 0) if existing else 0
        placeholders = ','.join(['%s'] * len(fuente_prefijos))
        fuente = conn.execute(
            f'''SELECT * FROM ncf
                WHERE activo = 1 AND UPPER(prefijo) IN ({placeholders})
                ORDER BY id LIMIT 1''',
            tuple(p.upper() for p in fuente_prefijos),
        ).fetchone()
        if fuente:
            tam = int(fuente.get('tamaño') or fuente.get('tamano') or 10)
            if fuente.get('fecha_fin'):
                fecha_fin = fuente['fecha_fin']
        if existing:
            conn.execute(
                '''UPDATE ncf SET tipo = %s, prefijo = %s, tamaño = %s,
                          fecha_fin = COALESCE(fecha_fin, %s), activo = 1
                   WHERE id = %s''',
                (tipo, prefijo, tam, fecha_fin, existing['id']),
            )
            return existing['id']
        conn.execute(
            '''INSERT INTO ncf (tipo, prefijo, tamaño, ultimo_numero, fecha_fin, activo)
               VALUES (%s, %s, %s, %s, %s, 1)''',
            (tipo, prefijo, tam, ultimo, fecha_fin),
        )
        return conn.lastrowid

    b04 = _upsert(
        prefijo='B04',
        tipo='NOTAS DE CREDITO PAPEL',
        fuente_prefijos=('E31', 'B01'),
    )
    e34 = _upsert(
        prefijo='E34',
        tipo='NOTAS DE CREDITO ELECTRONICA',
        fuente_prefijos=('E31', 'E34'),
    )
    print(f"✅ NCF notas de crédito listos: B04 id={b04}, E34 id={e34}")


def _ensure_facturacion_schema() -> None:
    global _FACTURACION_SCHEMA_READY
    if _FACTURACION_SCHEMA_READY:
        return

    try:
        conn = get_db_connection()
        try:
            # Verificar columna ncf_id_default en ars
            conn.execute("SELECT ncf_id_default FROM ars LIMIT 1")
        except Exception:
            # Agregar columna si no existe
            conn.execute("ALTER TABLE ars ADD COLUMN ncf_id_default INT NULL")
            try:
                conn.commit()
            except Exception:
                pass
            print("✅ Migración aplicada: ars.ncf_id_default")

        try:
            conn.execute('''
                CREATE TABLE IF NOT EXISTS dgii_config (
                    id INT PRIMARY KEY,
                    ambiente VARCHAR(20) NOT NULL DEFAULT 'PRUEBAS',
                    rnc_emisor VARCHAR(20) NULL,
                    razon_social_emisor VARCHAR(200) NULL,
                    direccion_emisor VARCHAR(255) NULL,
                    fecha_vencimiento_secuencia VARCHAR(20) NULL,
                    cert_path TEXT NULL,
                    cert_fingerprint VARCHAR(128) NULL,
                    cert_not_after VARCHAR(40) NULL,
                    passphrase_encrypted TEXT NULL,
                    last_test_at TIMESTAMP NULL,
                    last_test_json LONGTEXT NULL,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
                )
            ''')
            # Columnas nuevas si la tabla ya existía (Fase A)
            for col_sql in (
                "ALTER TABLE dgii_config ADD COLUMN razon_social_emisor VARCHAR(200) NULL",
                "ALTER TABLE dgii_config ADD COLUMN direccion_emisor VARCHAR(255) NULL",
                "ALTER TABLE dgii_config ADD COLUMN fecha_vencimiento_secuencia VARCHAR(20) NULL",
            ):
                try:
                    conn.execute(col_sql)
                except Exception:
                    pass
            conn.execute('''
                CREATE TABLE IF NOT EXISTS ecf_envios (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    factura_id INT NULL,
                    nota_credito_id INT NULL,
                    tipoe_cf INT NULL,
                    encf VARCHAR(20) NULL,
                    track_id VARCHAR(100) NULL,
                    codigo_seguridad VARCHAR(20) NULL,
                    ambiente VARCHAR(20) NULL,
                    estado VARCHAR(80) NULL,
                    error_text TEXT NULL,
                    respuesta_json LONGTEXT NULL,
                    xml_firmado LONGTEXT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                    INDEX idx_ecf_factura (factura_id),
                    INDEX idx_ecf_nota_credito (nota_credito_id),
                    INDEX idx_ecf_track (track_id)
                )
            ''')
            for col_sql in (
                "ALTER TABLE ecf_envios ADD COLUMN nota_credito_id INT NULL",
                '''
                CREATE TABLE IF NOT EXISTS notas_credito (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    factura_id INT NOT NULL,
                    ncf_id INT NOT NULL,
                    ncf_numero VARCHAR(30) NOT NULL,
                    fecha_nota DATE NOT NULL,
                    codigo_modificacion TINYINT NOT NULL DEFAULT 3,
                    razon_modificacion VARCHAR(250) NULL,
                    total DECIMAL(14,2) NOT NULL DEFAULT 0,
                    emision_tipo VARCHAR(20) NOT NULL DEFAULT 'ECF',
                    activo TINYINT DEFAULT 1,
                    created_by VARCHAR(120) NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    INDEX idx_nc_factura (factura_id)
                )
                ''',
                "ALTER TABLE notas_credito ADD COLUMN emision_tipo VARCHAR(20) NOT NULL DEFAULT 'ECF'",
                '''
                CREATE TABLE IF NOT EXISTS notas_credito_detalle (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    nota_credito_id INT NOT NULL,
                    facturas_detalle_id INT NOT NULL,
                    monto DECIMAL(14,2) NOT NULL,
                    INDEX idx_ncd_nota (nota_credito_id),
                    INDEX idx_ncd_linea (facturas_detalle_id)
                )
                ''',
            ):
                try:
                    conn.execute(col_sql)
                except Exception:
                    pass
            try:
                conn.commit()
            except Exception:
                pass
            try:
                _alinear_ncf_ecf_con_ars(conn)
                _ensure_ncf_notas_credito(conn)
                conn.commit()
            except Exception as e_ncf:
                print(f"⚠️ No se pudieron alinear NCF e-CF / ARS: {e_ncf}")
        except Exception as e:
            print(f"⚠️ No se pudo preparar dgii_config/ecf_envios: {e}")
        finally:
            conn.close()
    except Exception as e:
        # No bloquear requests del sitio completo por una migración
        print(f"⚠️ No se pudo verificar/aplicar migración facturación: {e}")
    finally:
        _FACTURACION_SCHEMA_READY = True


@app.before_request
def ensure_facturacion_schema_before_request():
    # Solo ejecutar cuando estemos en rutas de facturación
    if request.path and request.path.startswith('/facturacion'):
        _ensure_facturacion_schema()

def init_db():
    """Inicializar la base de datos"""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    print(f"✅ Base de datos conectada: {DATABASE_TYPE}")
    
    # Tabla de servicios
    cursor.execute(adapt_sql_for_database('''
        CREATE TABLE IF NOT EXISTS services (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            description TEXT NOT NULL,
            icon TEXT,
            price_range TEXT,
            duration TEXT,
            active BOOLEAN DEFAULT 1
        )
    '''))
    
    # Tabla de usuarios para autenticación
    cursor.execute(adapt_sql_for_database('''
        CREATE TABLE IF NOT EXISTS usuarios (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nombre TEXT NOT NULL,
            email VARCHAR(255) UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            perfil TEXT NOT NULL CHECK(perfil IN ('Administrador', 'Nivel 2', 'Registro de Facturas')),
            activo BOOLEAN DEFAULT 1,
            password_temporal BOOLEAN DEFAULT 0,
            token_recuperacion TEXT,
            token_expiracion TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            last_login TIMESTAMP
        )
    '''))
    
    # Tabla de testimonios
    cursor.execute(adapt_sql_for_database('''
        CREATE TABLE IF NOT EXISTS testimonials (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_name TEXT NOT NULL,
            patient_initials TEXT,
            testimonial_text TEXT NOT NULL,
            rating INTEGER DEFAULT 5,
            approved BOOLEAN DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            display_date DATE
        )
    '''))
    
    # Tabla de mensajes de contacto
    cursor.execute(adapt_sql_for_database('''
        CREATE TABLE IF NOT EXISTS contact_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email VARCHAR(255) NOT NULL,
            phone TEXT,
            subject TEXT NOT NULL,
            message TEXT NOT NULL,
            `read` BOOLEAN DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    '''))
    
    # Tabla de lista negra de emails (blacklist)
    cursor.execute(adapt_sql_for_database('''
        CREATE TABLE IF NOT EXISTS email_blacklist (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email VARCHAR(255) UNIQUE NOT NULL,
            blocked_by VARCHAR(255) NOT NULL,
            reason TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    '''))
    
    # Tabla de configuración del sitio (para temas y configuraciones generales)
    cursor.execute(adapt_sql_for_database('''
        CREATE TABLE IF NOT EXISTS configuracion_sitio (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            clave VARCHAR(100) UNIQUE NOT NULL,
            valor VARCHAR(255),
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    '''))
    
    # Insertar configuración por defecto si no existe
    try:
        cursor.execute(adapt_sql_for_database('''
            INSERT INTO configuracion_sitio (clave, valor) 
            VALUES ('tema_principal', 'original')
        '''))
    except:
        pass  # Ya existe, no hacer nada
    
    # Tabla de citas
    cursor.execute(adapt_sql_for_database('''
        CREATE TABLE IF NOT EXISTS appointments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            first_name TEXT NOT NULL,
            last_name TEXT NOT NULL,
            email VARCHAR(255),
            phone TEXT NOT NULL,
            appointment_date TEXT,
            appointment_time TEXT,
            appointment_type TEXT NULL,
            medical_insurance TEXT NULL,
            emergency_datetime TEXT,
            reason TEXT,
            status VARCHAR(50) DEFAULT 'pending',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    '''))
    
    # Verificar si la columna medical_insurance existe, si no, agregarla
    try:
        cursor.execute("SELECT medical_insurance FROM appointments LIMIT 1")
    except:
        cursor.execute("ALTER TABLE appointments ADD COLUMN medical_insurance TEXT NULL")
        print("✅ Columna 'medical_insurance' agregada a la tabla appointments")

    # Servicio y seguro ya no se piden en el formulario: permitir NULL
    for _col in ('appointment_type', 'medical_insurance'):
        try:
            cursor.execute(f"ALTER TABLE appointments MODIFY COLUMN {_col} TEXT NULL")
        except Exception as _e:
            print(f"⚠️ No se pudo hacer nullable appointments.{_col}: {_e}")
    
    # Verificar si la columna appointment_time existe, si no, agregarla
    try:
        cursor.execute("SELECT appointment_time FROM appointments LIMIT 1")
    except:
        cursor.execute("ALTER TABLE appointments ADD COLUMN appointment_time VARCHAR(10)")
        print("✅ Columna 'appointment_time' agregada a la tabla appointments")
    
    # Verificar si la columna emergency_datetime existe, si no, agregarla
    try:
        cursor.execute("SELECT emergency_datetime FROM appointments LIMIT 1")
    except:
        cursor.execute("ALTER TABLE appointments ADD COLUMN emergency_datetime VARCHAR(50)")
        print("✅ Columna 'emergency_datetime' agregada a la tabla appointments")

    # Conversaciones anónimas con Sofía (para el informe semanal; se borran a los 90 días)
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS sofia_conversaciones (
            id INT AUTO_INCREMENT PRIMARY KEY,
            conv_id VARCHAR(40) NOT NULL UNIQUE,
            pagina VARCHAR(120),
            mensajes MEDIUMTEXT,
            turnos_paciente INT DEFAULT 0,
            cita_creada TINYINT(1) DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            INDEX idx_sofia_conv_updated (updated_at)
        )
    ''')

    # Artículos para Google: Claude escribe borradores, la doctora los aprueba en /admin/articulos
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS articulos (
            id INT AUTO_INCREMENT PRIMARY KEY,
            slug VARCHAR(120) NOT NULL UNIQUE,
            tema VARCHAR(255),
            titulo VARCHAR(200),
            meta_descripcion VARCHAR(300),
            resumen TEXT,
            cuerpo MEDIUMTEXT,
            preguntas MEDIUMTEXT,
            puntos_revisar TEXT,
            estado VARCHAR(20) NOT NULL DEFAULT 'generando',
            origen VARCHAR(20) DEFAULT 'automatico',
            error_msg TEXT,
            modelo VARCHAR(60),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            published_at DATETIME NULL,
            INDEX idx_articulos_estado (estado, published_at)
        )
    ''')

    # Horario semanal configurable (día de semana + rango de horas)
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS appointment_weekly_schedule (
            day_of_week TINYINT NOT NULL,
            enabled TINYINT(1) NOT NULL DEFAULT 0,
            start_time VARCHAR(5) NOT NULL DEFAULT '09:00',
            end_time VARCHAR(5) NOT NULL DEFAULT '17:00',
            slot_minutes INT NOT NULL DEFAULT 30,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            PRIMARY KEY (day_of_week)
        )
    ''')
    for day, enabled, start, end, slot in _DEFAULT_WEEKLY_SCHEDULE:
        cursor.execute('''
            INSERT IGNORE INTO appointment_weekly_schedule
                (day_of_week, enabled, start_time, end_time, slot_minutes)
            VALUES (%s, %s, %s, %s, %s)
        ''', (day, enabled, start, end, slot))

    # Preferencias de recordatorio anual (opt-in)
    cursor.execute(adapt_sql_for_database('''
        CREATE TABLE IF NOT EXISTS patient_followup_prefs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email VARCHAR(255) NOT NULL,
            first_name TEXT,
            last_name TEXT,
            phone TEXT,
            annual_opt_in BOOLEAN DEFAULT 0,
            unsubscribed_at TIMESTAMP NULL,
            last_annual_sent_at TIMESTAMP NULL,
            annual_cycle_sent_count INT DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    '''))
    try:
        cursor.execute('CREATE UNIQUE INDEX idx_followup_prefs_email ON patient_followup_prefs (email)')
    except Exception:
        pass
    try:
        cursor.execute('SELECT annual_cycle_sent_count FROM patient_followup_prefs LIMIT 1')
    except Exception:
        cursor.execute('ALTER TABLE patient_followup_prefs ADD COLUMN annual_cycle_sent_count INT DEFAULT 0')
        print("✅ Columna 'annual_cycle_sent_count' agregada a patient_followup_prefs")
    
    # Tabla de tratamientos estéticos ginecológicos
    cursor.execute(adapt_sql_for_database('''
        CREATE TABLE IF NOT EXISTS aesthetic_treatments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            description TEXT NOT NULL,
            icon TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    '''))
    
    # Tabla de contador de visitas
    cursor.execute(adapt_sql_for_database('''
        CREATE TABLE IF NOT EXISTS site_visits (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            total_visits INTEGER DEFAULT 0,
            last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    '''))
    
    # Inicializar contador si no existe (MySQL)
    cursor.execute('INSERT IGNORE INTO site_visits (id, total_visits) VALUES (1, 0)')
    
    # ============ TABLAS DE FACTURACIÓN ============
    
    # Tabla de ARS (Administradoras de Riesgos de Salud)
    cursor.execute(adapt_sql_for_database('''
        CREATE TABLE IF NOT EXISTS ars (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nombre_ars VARCHAR(255) NOT NULL,
            rnc TEXT NOT NULL,
            ncf_id_default INTEGER,
            activo BOOLEAN DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    '''))

    # Agregar columna ncf_id_default a ars si no existe
    try:
        cursor.execute("SELECT ncf_id_default FROM ars LIMIT 1")
    except:
        cursor.execute("ALTER TABLE ars ADD COLUMN ncf_id_default INTEGER")
        print("✅ Columna 'ncf_id_default' agregada a la tabla ars")
    
    # Tabla de Médicos
    cursor.execute(adapt_sql_for_database('''
        CREATE TABLE IF NOT EXISTS medicos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nombre VARCHAR(255) NOT NULL,
            especialidad TEXT NOT NULL,
            cedula VARCHAR(50) NOT NULL UNIQUE,
            email VARCHAR(255),
            activo BOOLEAN DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    '''))
    
    # Agregar columna email si no existe
    try:
        cursor.execute("SELECT email FROM medicos LIMIT 1")
    except:
        cursor.execute("ALTER TABLE medicos ADD COLUMN email VARCHAR(255)")
        print("✅ Columna 'email' agregada a la tabla medicos")
    
    # Agregar columna exequatur si no existe
    try:
        cursor.execute("SELECT exequatur FROM medicos LIMIT 1")
    except:
        cursor.execute("ALTER TABLE medicos ADD COLUMN exequatur TEXT")
        print("✅ Columna 'exequatur' agregada a la tabla medicos")
    
    # Agregar columna factura si no existe (indica si está habilitado para facturar)
    try:
        cursor.execute("SELECT factura FROM medicos LIMIT 1")
    except:
        cursor.execute("ALTER TABLE medicos ADD COLUMN factura BOOLEAN DEFAULT 0")
        print("✅ Columna 'factura' agregada a la tabla medicos")
    
    # Tabla de Centros Médicos
    cursor.execute(adapt_sql_for_database('''
        CREATE TABLE IF NOT EXISTS centros_medicos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nombre VARCHAR(255) NOT NULL,
            direccion TEXT NOT NULL,
            rnc VARCHAR(50) NOT NULL,
            telefono VARCHAR(50),
            activo BOOLEAN DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    '''))
    
    # Tabla de Relación Médico-Centro (muchos a muchos)
    cursor.execute(adapt_sql_for_database('''
        CREATE TABLE IF NOT EXISTS medico_centro (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            medico_id INTEGER NOT NULL,
            centro_id INTEGER NOT NULL,
            activo BOOLEAN DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (medico_id) REFERENCES medicos(id),
            FOREIGN KEY (centro_id) REFERENCES centros_medicos(id),
            UNIQUE(medico_id, centro_id)
        )
    '''))
    
    # Agregar columnas ncf_id y ncf_numero a facturas si no existen
    try:
        cursor.execute("SELECT ncf_id FROM facturas LIMIT 1")
    except:
        cursor.execute("ALTER TABLE facturas ADD COLUMN ncf_id INTEGER")
        print("✅ Columna 'ncf_id' agregada a la tabla facturas")
    
    try:
        cursor.execute("SELECT ncf_numero FROM facturas LIMIT 1")
    except:
        cursor.execute("ALTER TABLE facturas ADD COLUMN ncf_numero TEXT")
        print("✅ Columna 'ncf_numero' agregada a la tabla facturas")
    
    # Agregar columna fecha_fin a NCF si no existe
    try:
        cursor.execute("SELECT fecha_fin FROM ncf LIMIT 1")
    except:
        cursor.execute("ALTER TABLE ncf ADD COLUMN fecha_fin DATE")
        print("✅ Columna 'fecha_fin' agregada a la tabla ncf")
    
    # Agregar columna password_temporal a usuarios si no existe
    try:
        cursor.execute("SELECT password_temporal FROM usuarios LIMIT 1")
    except:
        cursor.execute("ALTER TABLE usuarios ADD COLUMN password_temporal BOOLEAN DEFAULT 0")
        print("✅ Columna 'password_temporal' agregada a la tabla usuarios")
    
    # Crear índices para optimizar consultas
    # NOTA: Los índices ya se crean en el script SQL y en create_database_indexes()
    # MySQL no soporta CREATE INDEX IF NOT EXISTS
    # cursor.execute("CREATE INDEX IF NOT EXISTS idx_facturas_detalle_estado ON facturas_detalle(estado)")
    # cursor.execute("CREATE INDEX IF NOT EXISTS idx_facturas_detalle_factura_id ON facturas_detalle(factura_id)")
    # cursor.execute("CREATE INDEX IF NOT EXISTS idx_facturas_detalle_medico_id ON facturas_detalle(medico_id)")
    # cursor.execute("CREATE INDEX IF NOT EXISTS idx_facturas_detalle_ars_id ON facturas_detalle(ars_id)")
    # cursor.execute("CREATE INDEX IF NOT EXISTS idx_facturas_fecha ON facturas(fecha_factura)")
    # cursor.execute("CREATE INDEX IF NOT EXISTS idx_appointments_date ON appointments(appointment_date)")
    # cursor.execute("CREATE INDEX IF NOT EXISTS idx_contact_messages_read ON contact_messages(read)")
    print("✅ Índices de base de datos creados/verificados")
    
    # Tabla de Código ARS (relación médico-ars con su código)
    cursor.execute(adapt_sql_for_database('''
        CREATE TABLE IF NOT EXISTS codigo_ars (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            medico_id INTEGER NOT NULL,
            ars_id INTEGER NOT NULL,
            codigo_ars TEXT NOT NULL,
            activo BOOLEAN DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (medico_id) REFERENCES medicos(id),
            FOREIGN KEY (ars_id) REFERENCES ars(id),
            UNIQUE(medico_id, ars_id)
        )
    '''))
    
    # Tabla de Tipos de Servicios
    cursor.execute(adapt_sql_for_database('''
        CREATE TABLE IF NOT EXISTS tipos_servicios (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            descripcion TEXT NOT NULL,
            precio_base REAL DEFAULT 0,
            activo BOOLEAN DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    '''))
    
    # Tabla de NCF (Números de Comprobante Fiscal)
    cursor.execute(adapt_sql_for_database('''
        CREATE TABLE IF NOT EXISTS ncf (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tipo TEXT NOT NULL,
            prefijo TEXT NOT NULL,
            tamaño INTEGER NOT NULL,
            ultimo_numero INTEGER DEFAULT 0,
            activo BOOLEAN DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    '''))
    
    # Tabla de Pacientes (Maestra)
    cursor.execute(adapt_sql_for_database('''
        CREATE TABLE IF NOT EXISTS pacientes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nss VARCHAR(50) NOT NULL,
            nombre VARCHAR(255) NOT NULL,
            ars_id INTEGER,
            activo BOOLEAN DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (ars_id) REFERENCES ars(id),
            UNIQUE(nss, ars_id)
        )
    '''))
    
    # Tabla de Facturas (Encabezado)
    try:
        cursor.execute(adapt_sql_for_database('''
            CREATE TABLE IF NOT EXISTS facturas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                numero_factura TEXT,
                ncf TEXT,
                fecha_factura DATE NOT NULL,
                medico_id INTEGER NOT NULL,
                ars_id INTEGER NOT NULL,
                total REAL DEFAULT 0,
                observaciones TEXT,
                activo BOOLEAN DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (medico_id) REFERENCES medicos(id),
                FOREIGN KEY (ars_id) REFERENCES ars(id)
            )
        '''))
        print("✅ Tabla 'facturas' creada/verificada")
    except Exception as e:
        print(f"❌ Error creando tabla facturas: {e}")
        raise
    
    # Tabla de Detalle de Facturas (Líneas)
    cursor.execute(adapt_sql_for_database('''
        CREATE TABLE IF NOT EXISTS facturas_detalle (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            factura_id INTEGER,
            paciente_id INTEGER NOT NULL,
            nss VARCHAR(50) NOT NULL,
            nombre_paciente TEXT NOT NULL,
            fecha_servicio DATE NOT NULL,
            autorizacion TEXT,
            servicio_id INTEGER NOT NULL,
            descripcion_servicio TEXT NOT NULL,
            monto REAL NOT NULL,
            medico_id INTEGER,
            medico_consulta INTEGER NOT NULL,
            ars_id INTEGER NOT NULL,
            estado VARCHAR(50) DEFAULT 'pendiente',
            activo BOOLEAN DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (factura_id) REFERENCES facturas(id),
            FOREIGN KEY (paciente_id) REFERENCES pacientes(id),
            FOREIGN KEY (servicio_id) REFERENCES tipos_servicios(id),
            FOREIGN KEY (medico_id) REFERENCES medicos(id),
            FOREIGN KEY (medico_consulta) REFERENCES medicos(id),
            FOREIGN KEY (ars_id) REFERENCES ars(id)
        )
    '''))
    
    # Crear usuario por defecto si no existe
    cursor.execute('SELECT COUNT(*) as count FROM usuarios')
    result = cursor.fetchone()
    count = result['count'] if isinstance(result, dict) else result[0]
    
    if count == 0:
        # Usuario por defecto: ing.fpaula@gmail.com - Francisco Paula
        # Normalizar email a lowercase para evitar problemas de case-sensitivity
        admin_email = 'ing.fpaula@gmail.com'.lower()
        password_hash = generate_password_hash('2416Xpos@')
        cursor.execute('''
            INSERT INTO usuarios (nombre, email, password_hash, perfil, activo, password_temporal)
            VALUES (%s, %s, %s, %s, 1, 0)
        ''', ('Francisco Paula', admin_email, password_hash, 'Administrador'))
        print(f"✅ Usuario por defecto creado: {admin_email}")
    
    conn.commit()
    conn.close()
    print("✅ Base de datos inicializada correctamente")
    
    # Crear índices críticos para optimización
    create_database_indexes()

def adapt_sql_for_database(sql):
    """Adaptar consultas SQL para MySQL"""
    # Cambios específicos para MySQL
    sql = sql.replace('INTEGER PRIMARY KEY AUTOINCREMENT', 'INT AUTO_INCREMENT PRIMARY KEY')
    sql = sql.replace('BOOLEAN', 'TINYINT(1)')
    sql = sql.replace('TIMESTAMP DEFAULT CURRENT_TIMESTAMP', 'TIMESTAMP DEFAULT CURRENT_TIMESTAMP')
    sql = sql.replace('CURRENT_TIMESTAMP', 'NOW()')
    sql = sql.replace('TEXT', 'TEXT')
    sql = sql.replace('REAL', 'DECIMAL(10,2)')
    sql = sql.replace('BLOB', 'LONGBLOB')
    sql = sql.replace('INTEGER', 'INT')
    return sql

class MySQLConnectionWrapper:
    """Wrapper para hacer que PyMySQL se comporte como SQLite con conn.execute()"""
    def __init__(self, connection):
        self._conn = connection
        self._cursor = None
    
    def execute(self, query, params=None):
        """Ejecutar query y devolver cursor - ESCAPA % en parámetros"""
        self._cursor = self._conn.cursor()
        if params:
            # ✅ SOLUCIÓN: Escapar % en los parámetros para evitar interpolación de PyMySQL
            escaped_params = []
            for param in params:
                if isinstance(param, str) and '%' in param:
                    # Duplicar % para escaparlo: % -> %%
                    escaped_params.append(param.replace('%', '%%'))
                else:
                    escaped_params.append(param)
            self._cursor.execute(query, tuple(escaped_params))
        else:
            self._cursor.execute(query)
        return self._cursor
    
    def commit(self):
        return self._conn.commit()
    
    def rollback(self):
        return self._conn.rollback()
    
    def close(self):
        if self._cursor:
            self._cursor.close()
        return self._conn.close()
    
    def cursor(self):
        return self._conn.cursor()

    @property
    def lastrowid(self):
        return self._cursor.lastrowid if self._cursor else None

def get_db_connection():
    """Obtener conexión a MySQL con optimizaciones - RETORNA WRAPPER"""
    try:
        # Conectar a MySQL con pool settings para evitar rate limit
        config = DATABASE_CONFIG.copy()
        config['cursorclass'] = pymysql.cursors.DictCursor
        config['connect_timeout'] = 60  # Aumentado para Railway
        config['read_timeout'] = 60     # Aumentado para Railway
        config['write_timeout'] = 60    # Aumentado para Railway
        # Reutilizar conexiones
        config['autocommit'] = True  # Evita mantener transacciones abiertas
        
        conn = pymysql.connect(**config)
        
        # ✅ RETORNAR WRAPPER que permite conn.execute()
        return MySQLConnectionWrapper(conn)
    except Exception as e:
        print(f"❌ Error al conectar a MySQL: {e}")
        print(f"   Host: {DATABASE_CONFIG.get('host', 'N/A')}")
        print(f"   Database: {DATABASE_CONFIG.get('database', 'N/A')}")
        
        # Si falla por rate limit, esperar y reintentar
        if "rate limit" in str(e).lower() or "too many connections" in str(e).lower():
            print("⚠️ Rate limit detectado - esperando 2 segundos...")
            import time
            time.sleep(2)
            # Reintentar UNA vez
            try:
                conn = pymysql.connect(**config)
                return MySQLConnectionWrapper(conn)
            except:
                pass
        
        raise e

_TABLAS_NUEVAS_OK = False


def _preparar_tablas_nuevas():
    """Tablas y cambios recientes. init_db() solo corre con `python app_simple.py`, NO con gunicorn
    (Railway), así que esto se ejecuta al importar la app y, si falló, otra vez al primer uso."""
    global _TABLAS_NUEVAS_OK
    if _TABLAS_NUEVAS_OK:
        return True
    try:
        conn = get_db_connection()
    except Exception as e:
        print(f"⚠️ Tablas nuevas: sin conexión a MySQL todavía: {e}")
        return False
    try:
        cur = conn.cursor()
        cur.execute('''
            CREATE TABLE IF NOT EXISTS sofia_conversaciones (
                id INT AUTO_INCREMENT PRIMARY KEY,
                conv_id VARCHAR(40) NOT NULL UNIQUE,
                pagina VARCHAR(120),
                mensajes MEDIUMTEXT,
                turnos_paciente INT DEFAULT 0,
                cita_creada TINYINT(1) DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                INDEX idx_sofia_conv_updated (updated_at)
            )
        ''')
        cur.execute('''
            CREATE TABLE IF NOT EXISTS articulos (
                id INT AUTO_INCREMENT PRIMARY KEY,
                slug VARCHAR(120) NOT NULL UNIQUE,
                tema VARCHAR(255),
                titulo VARCHAR(200),
                meta_descripcion VARCHAR(300),
                resumen TEXT,
                cuerpo MEDIUMTEXT,
                preguntas MEDIUMTEXT,
                puntos_revisar TEXT,
                estado VARCHAR(20) NOT NULL DEFAULT 'generando',
                origen VARCHAR(20) DEFAULT 'automatico',
                error_msg TEXT,
                modelo VARCHAR(60),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                published_at DATETIME NULL,
                INDEX idx_articulos_estado (estado, published_at)
            )
        ''')
        # Registro de cada correo enviado (para auditar entregas desde el panel)
        cur.execute('''
            CREATE TABLE IF NOT EXISTS email_envios (
                id INT AUTO_INCREMENT PRIMARY KEY,
                destino VARCHAR(255),
                asunto VARCHAR(255),
                ok TINYINT(1) DEFAULT 0,
                proveedor_id VARCHAR(120),
                detalle TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_email_envios_fecha (created_at)
            )
        ''')
        # Servicio y seguro ya no se piden en el formulario: deben aceptar NULL
        cur.execute('''SELECT COLUMN_NAME, IS_NULLABLE FROM information_schema.COLUMNS
                       WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'appointments'
                         AND COLUMN_NAME IN ('appointment_type', 'medical_insurance')''')
        for col in cur.fetchall() or []:
            if str(col['IS_NULLABLE']).upper() == 'NO':
                cur.execute(f"ALTER TABLE appointments MODIFY COLUMN {col['COLUMN_NAME']} TEXT NULL")
                print(f"✅ appointments.{col['COLUMN_NAME']} ahora acepta NULL")
        # Nota corta interna del consultorio en cada cita (p. ej. por qué se canceló). No se envía al paciente.
        cur.execute('''SELECT COUNT(*) AS n FROM information_schema.COLUMNS
                       WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'appointments' AND COLUMN_NAME = 'admin_note' ''')
        if not int((cur.fetchone() or {}).get('n') or 0):
            cur.execute("ALTER TABLE appointments ADD COLUMN admin_note VARCHAR(255) NULL")
            print("✅ Columna 'admin_note' agregada a la tabla appointments")
        conn.commit()
        _TABLAS_NUEVAS_OK = True
        print("✅ Tablas de Sofía y artículos listas")
    except Exception as e:
        print(f"⚠️ No se pudieron preparar las tablas nuevas: {e}")
    finally:
        conn.close()
    return _TABLAS_NUEVAS_OK


try:
    _preparar_tablas_nuevas()
except Exception as _e:
    print(f"⚠️ Tablas nuevas al arrancar: {_e}")


def increment_visit_counter():
    """Incrementar el contador de visitas del sitio"""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute('''
            UPDATE site_visits 
            SET total_visits = total_visits + 1, 
                last_updated = CURRENT_TIMESTAMP 
            WHERE id = 1
        ''')
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"Error al incrementar contador de visitas: {e}")

def obtener_configuracion(clave, default='original'):
    """Obtener valor de configuración del sitio"""
    try:
        conn = get_db_connection()
        config = conn.execute(
            'SELECT valor FROM configuracion_sitio WHERE clave = %s',
            (clave,)
        ).fetchone()
        conn.close()
        
        if config and config['valor']:
            return config['valor']
        return default
    except Exception as e:
        print(f"Error al obtener configuración {clave}: {e}")
        return default

def actualizar_configuracion(clave, valor):
    """Actualizar o crear configuración del sitio"""
    try:
        conn = get_db_connection()
        
        # Verificar si existe
        existe = conn.execute(
            'SELECT id FROM configuracion_sitio WHERE clave = %s',
            (clave,)
        ).fetchone()
        
        if existe:
            # Actualizar
            conn.execute(
                'UPDATE configuracion_sitio SET valor = %s, updated_at = CURRENT_TIMESTAMP WHERE clave = %s',
                (valor, clave)
            )
        else:
            # Insertar
            conn.execute(
                'INSERT INTO configuracion_sitio (clave, valor) VALUES (%s, %s)',
                (clave, valor)
            )
        
        conn.commit()
        conn.close()
        return True
    except Exception as e:
        print(f"Error al actualizar configuración {clave}: {e}")
        return False

def create_database_indexes():
    """Verificar y crear índices críticos si no existen - MySQL optimized"""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # Obtener lista de índices existentes en la base de datos
        cursor.execute("""
            SELECT DISTINCT INDEX_NAME 
            FROM INFORMATION_SCHEMA.STATISTICS 
            WHERE TABLE_SCHEMA = DATABASE()
        """)
        existing_indexes = {row['INDEX_NAME'] for row in cursor.fetchall()}
        
        print(f"🔧 Verificando índices de base de datos... ({len(existing_indexes)} existentes)")
        
        # Índices críticos para mejorar velocidad
        indexes = {
            # Facturas Detalle (tabla más consultada)
            "idx_facturas_detalle_estado_activo": "CREATE INDEX idx_facturas_detalle_estado_activo ON facturas_detalle(estado, activo)",
            "idx_facturas_detalle_ars_estado": "CREATE INDEX idx_facturas_detalle_ars_estado ON facturas_detalle(ars_id, estado, activo)",
            "idx_facturas_detalle_medico_estado": "CREATE INDEX idx_facturas_detalle_medico_estado ON facturas_detalle(medico_id, estado, activo)",
            "idx_facturas_detalle_fecha_servicio": "CREATE INDEX idx_facturas_detalle_fecha_servicio ON facturas_detalle(fecha_servicio)",
            "idx_facturas_detalle_nss": "CREATE INDEX idx_facturas_detalle_nss ON facturas_detalle(nss)",
            "idx_facturas_detalle_factura_id": "CREATE INDEX idx_facturas_detalle_factura_id ON facturas_detalle(factura_id, activo)",
            
            # Pacientes
            "idx_pacientes_nss_ars_activo": "CREATE INDEX idx_pacientes_nss_ars_activo ON pacientes(nss, ars_id, activo)",
            "idx_pacientes_nombre_activo": "CREATE INDEX idx_pacientes_nombre_activo ON pacientes(nombre, activo)",
            "idx_pacientes_activo": "CREATE INDEX idx_pacientes_activo ON pacientes(activo)",
            
            # Facturas
            "idx_facturas_fecha_factura": "CREATE INDEX idx_facturas_fecha_factura ON facturas(fecha_factura)",
            "idx_facturas_medico_activo": "CREATE INDEX idx_facturas_medico_activo ON facturas(medico_id, activo)",
            "idx_facturas_ars_activo": "CREATE INDEX idx_facturas_ars_activo ON facturas(ars_id, activo)",
            "idx_facturas_activo": "CREATE INDEX idx_facturas_activo ON facturas(activo)",
            
            # Appointments
            "idx_appointments_status_created": "CREATE INDEX idx_appointments_status_created ON appointments(status, created_at)",
            "idx_appointments_date": "CREATE INDEX idx_appointments_date ON appointments(appointment_date)",
            "idx_appointments_email": "CREATE INDEX idx_appointments_email ON appointments(email)",
            
            # Contact Messages
            "idx_messages_read_created": "CREATE INDEX idx_messages_read_created ON contact_messages(`read`, created_at)",
            "idx_messages_email": "CREATE INDEX idx_messages_email ON contact_messages(email)",
            
            # Usuarios
            "idx_usuarios_email_activo": "CREATE INDEX idx_usuarios_email_activo ON usuarios(email, activo)",
            "idx_usuarios_activo": "CREATE INDEX idx_usuarios_activo ON usuarios(activo)",
            "idx_usuarios_perfil_activo": "CREATE INDEX idx_usuarios_perfil_activo ON usuarios(perfil, activo)",
            
            # Médicos
            "idx_medicos_activo_factura": "CREATE INDEX idx_medicos_activo_factura ON medicos(activo, factura)",
            "idx_medicos_email": "CREATE INDEX idx_medicos_email ON medicos(email)",
            "idx_medicos_nombre": "CREATE INDEX idx_medicos_nombre ON medicos(nombre)",
            
            # ARS
            "idx_ars_activo": "CREATE INDEX idx_ars_activo ON ars(activo)",
            "idx_ars_nombre": "CREATE INDEX idx_ars_nombre ON ars(nombre_ars)",
            
            # NCF
            "idx_ncf_activo": "CREATE INDEX idx_ncf_activo ON ncf(activo)",
            "idx_ncf_tipo_activo": "CREATE INDEX idx_ncf_tipo_activo ON ncf(tipo, activo)",
            
            # Código ARS
            "idx_codigo_ars_medico_ars": "CREATE INDEX idx_codigo_ars_medico_ars ON codigo_ars(medico_id, ars_id, activo)",
            "idx_codigo_ars_codigo": "CREATE INDEX idx_codigo_ars_codigo ON codigo_ars(codigo_ars)"
        }
        
        created_count = 0
        
        # Solo crear índices que NO existen
        for index_name, index_sql in indexes.items():
            if index_name not in existing_indexes:
                try:
                    cursor.execute(index_sql)
                    created_count += 1
                except Exception as e:
                    print(f"⚠️ Error creando {index_name}: {e}")
        
        conn.commit()
        conn.close()
        
        if created_count > 0:
            print(f"✅ Nuevos índices creados: {created_count}")
        print("✅ Índices de base de datos verificados")
        
    except Exception as e:
        print(f"❌ Error verificando índices: {e}")

def get_visit_count():
    """Obtener el número total de visitas del sitio"""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute('SELECT total_visits FROM site_visits WHERE id = 1')
        result = cursor.fetchone()
        conn.close()
        if result:
            return result['total_visits'] if isinstance(result, dict) else result[0]
        return 0
    except Exception as e:
        print(f"Error al obtener contador de visitas: {e}")
        return 0

def create_sample_data():
    """Crear datos de ejemplo"""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Verificar si ya existen datos
    cursor.execute('SELECT COUNT(*) as count FROM services')
    result = cursor.fetchone()
    count = result['count'] if isinstance(result, dict) else result[0]
    
    if count > 0:
        conn.close()
        return
    
    # Servicios de ejemplo
    services = [
        ('Consulta Ginecológica', 'Consulta ginecológica\nPapanicolau\nColposcopia/biopsias\nCirugías ginecológicas\nIrregularidad menstrual\nGenotipificación y manejo del virus de papiloma humano\nManejo del síndrome de ovario poliquístico\nPlanificación familiar\nMenopausia y climaterio', 'fas fa-female', 'Consultar', '45 min'),
        ('Consulta Obstétrica', 'Consulta de obstetricia\nConsulta preconcepcional\nControl prenatal\nSeguimiento de embarazo de alto riesgo\nPartos y cesáreas\nAsesoría en lactancia materna', 'fas fa-person-pregnant', 'Consultar', '60 min'),
        ('Ecografías', 'Estudios de imagen para diagnóstico y seguimiento del embarazo y condiciones ginecológicas.', 'fas fa-heartbeat', 'Consultar', '30 min'),
        ('Cirugía Ginecológica', 'Procedimientos quirúrgicos especializados en ginecología con técnicas avanzadas.', 'fas fa-cut', 'Consultar', 'Variable'),
        ('Planificación Familiar', 'Asesoría sobre métodos anticonceptivos y planificación reproductiva personalizada.', 'fas fa-calendar-check', 'Consultar', '30 min'),
        ('Tratamientos Estéticos Ginecológicos', 'Tecnología láser de última generación para rejuvenecimiento vaginal, blanqueamiento genital, corrección de cicatrices y más. Click para ver todos los tratamientos disponibles.', 'fas fa-wand-magic-sparkles', 'Ver Tratamientos', 'Variable')
    ]
    
    cursor.executemany('INSERT INTO services (name, description, icon, price_range, duration) VALUES (%s, %s, %s, %s, %s)', services)
    
    # Tratamientos Estéticos Ginecológicos
    aesthetic_treatments = [
        ('Rejuvenecimiento vaginal', 'Mejora la elasticidad y tonicidad del canal vaginal.\nReduce la sequedad y mejora la lubricación natural.\nFavorece la producción de colágeno y elastina.', 'fas fa-magic'),
        ('Blanqueamiento genital', 'Aclara la pigmentación de la vulva, periné o zona anal.\nUnifica el tono de la piel íntima.', 'fas fa-sun'),
        ('Tensado o lifting vulvar', 'Mejora la apariencia externa de los labios mayores y menores.\nCorrige leve flacidez o laxitud de la vulva.', 'fas fa-compress-arrows-alt'),
        ('Corrección de cicatrices postparto o episiotomía', 'Suaviza la textura, color y relieve de cicatrices.\nDisminuye molestias o retracciones cicatriciales.', 'fas fa-hand-holding-medical'),
        ('Atrofia vulvovaginal (Síndrome Genitourinario de la Menopausia)', 'Alivia sequedad, ardor, picazón y dispareunia.\nEstimula la regeneración del epitelio vaginal.', 'fas fa-leaf'),
        ('Incontinencia urinaria leve a moderada', 'Fortalece las paredes vaginales y la uretra.\nMejora el soporte del suelo pélvico.\nDisminuye las pérdidas de orina al toser o hacer esfuerzo.', 'fas fa-shield-alt'),
        ('Laxitud vaginal postparto o por envejecimiento', 'Reafirma los tejidos del canal vaginal.\nMejora la sensibilidad y la satisfacción sexual.', 'fas fa-heart'),
        ('Vulvodinia y vestibulodinia leves', 'Reduce el dolor crónico vulvar mediante la bioestimulación tisular.', 'fas fa-spa'),
        ('Condilomas vulvares o vaginales (verrugas por VPH)', 'Eliminación precisa de lesiones con mínima lesión tisular.', 'fas fa-exclamation-triangle'),
        ('Lesiones cervicales leves (ej. NIC I)', 'Vaporización controlada de lesiones benignas o displásicas superficiales.', 'fas fa-stethoscope'),
        ('Quistes o pólipos pequeños del cuello uterino o vulvares', 'Resección con mínimo sangrado y rápida cicatrización.', 'fas fa-cut'),
        ('Liquen escleroso vulvar (casos seleccionados)', 'Mejora la textura y síntomas, reduciendo picazón y ardor.\nEstimula la regeneración epitelial.', 'fas fa-microscope'),
    ]
    
    cursor.executemany('INSERT INTO aesthetic_treatments (name, description, icon) VALUES (%s, %s, %s)', aesthetic_treatments)
    
    # Pool de 50 testimonios variados con nombres diferentes
    testimonials = [
        ('María González', 'M.G.', 'La Dra. Shirley es una excelente profesional. Su atención es muy cuidadosa y me hizo sentir cómoda durante toda la consulta. Recomiendo sus servicios sin dudarlo.', 5),
        ('Ana Rodríguez', 'A.R.', 'Durante mi embarazo recibí un excelente cuidado prenatal. La doctora siempre estuvo disponible para resolver mis dudas y me acompañó en todo el proceso.', 5),
        ('Carmen López', 'C.L.', 'Profesional, empática y muy conocedora de su especialidad. Me ayudó mucho durante mi tratamiento y siempre me explicó todo claramente.', 5),
        ('Patricia Martínez', 'P.M.', 'Quedé muy satisfecha con la atención recibida. La Dra. Shirley es muy profesional y dedicada. Mi experiencia fue excelente.', 5),
        ('Laura Fernández', 'L.F.', 'Excelente doctora, muy humana y profesional. Me explicó todo con paciencia y me sentí muy bien atendida.', 5),
        ('Isabel Sánchez', 'I.S.', 'La mejor ginecóloga que he visitado. Su trato es excepcional y siempre está al tanto de los últimos avances médicos.', 5),
        ('Rosa Ramírez', 'R.R.', 'Muy agradecida por el cuidado durante mi embarazo. La Dra. Shirley hizo que todo fuera más fácil y tranquilo.', 5),
        ('Sofía Torres', 'S.T.', 'Profesional y cariñosa. Me sentí en muy buenas manos desde el primer momento. Totalmente recomendada.', 5),
        ('Gabriela Díaz', 'G.D.', 'Su conocimiento y experiencia son evidentes. Me ayudó muchísimo con mi tratamiento. Muy agradecida.', 5),
        ('Daniela Ruiz', 'D.R.', 'La Dra. Shirley es increíble. Siempre tan atenta y profesional. Mi familia y yo estamos muy contentas.', 5),
        ('Valeria Morales', 'V.M.', 'Excelente atención, instalaciones muy limpias y personal amable. La doctora es muy profesional.', 5),
        ('Natalia Jiménez', 'N.J.', 'Me encantó su forma de explicar todo. Es muy clara y paciente. Definitivamente volveré.', 5),
        ('Andrea Castro', 'A.C.', 'Gran profesional con mucha experiencia. Me sentí muy segura durante todo mi tratamiento.', 5),
        ('Carolina Vargas', 'C.V.', 'La recomiendo al 100%. Es una doctora excepcional que realmente se preocupa por sus pacientes.', 5),
        ('Lucía Herrera', 'L.H.', 'Trato excelente y muy profesional. Respondió todas mis preguntas con mucha paciencia.', 5),
        ('Elena Mendoza', 'E.M.', 'Muy satisfecha con la consulta. La Dra. Shirley es muy detallista y cuidadosa.', 5),
        ('Paula Ortiz', 'P.O.', 'Excelente doctora, muy preparada y con un trato humano excepcional. La mejor decisión.', 5),
        ('Mónica Silva', 'M.S.', 'Me acompañó durante todo mi embarazo con mucho profesionalismo. Muy agradecida.', 5),
        ('Victoria Reyes', 'V.R.', 'Súper recomendada. Es una doctora muy capacitada y con excelente trato humano.', 5),
        ('Diana Flores', 'D.F.', 'Muy profesional y atenta. Me explicó todo detalladamente y me sentí muy cómoda.', 5),
        ('Alejandra Cruz', 'A.C.', 'La mejor ginecóloga que he conocido. Su atención es personalizada y muy profesional.', 5),
        ('Mariana Guzmán', 'M.G.', 'Excelente experiencia. La doctora es muy profesional y el personal muy amable.', 5),
        ('Beatriz Rojas', 'B.R.', 'Muy contenta con mi consulta. La Dra. Shirley es excepcional en todos los aspectos.', 5),
        ('Cristina Medina', 'C.M.', 'Gran profesional con mucho conocimiento. Me sentí muy bien atendida y segura.', 5),
        ('Adriana Vega', 'A.V.', 'La recomiendo completamente. Es una doctora muy preparada y con excelente trato.', 5),
        ('Rocío Campos', 'R.C.', 'Muy satisfecha con el servicio. La doctora es muy profesional y dedicada.', 5),
        ('Teresa Santos', 'T.S.', 'Excelente atención durante todo mi embarazo. La Dra. Shirley es maravillosa.', 5),
        ('Silvia Peña', 'S.P.', 'Muy profesional y empática. Me ayudó muchísimo con mi tratamiento. Gracias.', 5),
        ('Julia Cortés', 'J.C.', 'La mejor experiencia que he tenido con una ginecóloga. Súper recomendada.', 5),
        ('Claudia Aguilar', 'C.A.', 'Excelente doctora, muy humana y profesional. Me sentí muy bien cuidada.', 5),
        ('Mercedes Luna', 'M.L.', 'Muy agradecida por su atención. Es una doctora excepcional con gran vocación.', 5),
        ('Lorena Chávez', 'L.C.', 'Profesional, cariñosa y muy preparada. La recomiendo sin dudarlo.', 5),
        ('Raquel Domínguez', 'R.D.', 'Excelente servicio y atención. La Dra. Shirley es muy profesional y dedicada.', 5),
        ('Susana Ramos', 'S.R.', 'Me encantó su trato y profesionalismo. Definitivamente la mejor ginecóloga.', 5),
        ('Verónica Gil', 'V.G.', 'Muy satisfecha con todo. La doctora es excelente y el personal muy amable.', 5),
        ('Pilar Núñez', 'P.N.', 'Gran experiencia. La Dra. Shirley es muy profesional y atenta con sus pacientes.', 5),
        ('Gloria Molina', 'G.M.', 'La mejor doctora. Su trato es excepcional y siempre te hace sentir cómoda.', 5),
        ('Cecilia Paredes', 'C.P.', 'Muy recomendada. Es una profesional de primera con excelente trato humano.', 5),
        ('Irene Fuentes', 'I.F.', 'Excelente atención y seguimiento. La Dra. Shirley es muy dedicada y profesional.', 5),
        ('Alicia Márquez', 'A.M.', 'Muy contenta con mi consulta. La doctora es muy profesional y empática.', 5),
        ('Rebeca Ibáñez', 'R.I.', 'La recomiendo al 100%. Es una doctora excepcional en todos los sentidos.', 5),
        ('Norma Guerrero', 'N.G.', 'Excelente profesional. Me ayudó muchísimo durante mi embarazo. Muy agradecida.', 5),
        ('Leticia Soto', 'L.S.', 'Muy profesional y atenta. Su trato es excepcional y su conocimiento impecable.', 5),
        ('Yolanda Ríos', 'Y.R.', 'Gran doctora con mucha experiencia. Me sentí muy segura bajo su cuidado.', 5),
        ('Amparo Navarro', 'A.N.', 'Excelente en todos los aspectos. La Dra. Shirley es una gran profesional.', 5),
        ('Dolores Romero', 'D.R.', 'Muy satisfecha con la atención recibida. La doctora es muy dedicada y profesional.', 5),
        ('Francisca León', 'F.L.', 'La mejor ginecóloga. Su trato es excepcional y siempre está disponible para ayudar.', 5),
        ('Antonia Blanco', 'A.B.', 'Excelente doctora y mejor persona. Me acompañó en todo mi proceso con mucho cariño.', 5),
        ('Josefina Pascual', 'J.P.', 'Muy profesional y humana. La Dra. Shirley es simplemente excepcional.', 5),
        ('Encarnación Cano', 'E.C.', 'Gran experiencia desde el primer día. La recomiendo completamente. Gracias doctora.', 5)
    ]
    
    cursor.executemany('INSERT INTO testimonials (patient_name, patient_initials, testimonial_text, rating, approved) VALUES (%s, %s, %s, %s, 1)', testimonials)
    
    conn.commit()
    conn.close()

# Rutas principales
# ============ CACHE SIMPLE PARA HOMEPAGE ============
homepage_cache = {
    'services': None,
    'testimonials': None,
    'timestamp': None
}

CACHE_DURATION = 300  # 5 minutos

def get_cached_homepage_data():
    """Obtener datos de homepage con cache de 5 minutos"""
    from datetime import datetime
    
    now = datetime.now()
    
    # Si no hay cache o expiró, recargar
    if (homepage_cache['timestamp'] is None or 
        (now - homepage_cache['timestamp']).total_seconds() > CACHE_DURATION):
        
        conn = get_db_connection()
        homepage_cache['services'] = conn.execute('SELECT * FROM services WHERE active = 1 LIMIT 6').fetchall()
        homepage_cache['testimonials'] = conn.execute('SELECT * FROM testimonials WHERE approved = 1').fetchall()
        homepage_cache['timestamp'] = now
        conn.close()
        
        print(f"🔄 Cache actualizado a las {now.strftime('%H:%M:%S')}")
    
    return homepage_cache['services'], homepage_cache['testimonials']

@app.route('/')
def index():
    """Página principal con testimonios rotativos"""
    from datetime import datetime, timedelta, timezone
    import random
    
    # Limpiar rate limits antiguos periódicamente (cada visita a inicio)
    try:
        cleanup_old_rate_limits()
    except:
        pass  # No detener la página si falla la limpieza
    
    # Incrementar contador de visitas (solo UNA VEZ por sesión, NO usuarios logueados)
    if not current_user.is_authenticated and not session.get('visit_counted'):
        increment_visit_counter()
        session['visit_counted'] = True  # Marcar que ya se contó esta sesión
    
    # Usar cache para datos (reduce consultas DB)
    services, all_testimonials = get_cached_homepage_data()
    
    # Rotación diaria de testimonios (zona horaria RD: UTC-4)
    tz_rd = timezone(timedelta(hours=-4))
    today = datetime.now(tz_rd)
    seed = today.timetuple().tm_yday
    random.seed(seed)
    
    testimonials_list = list(all_testimonials)
    random.shuffle(testimonials_list)
    selected_testimonials = testimonials_list[:3]  # Mostrar 3 en inicio
    
    # Asignar fechas dinámicas
    testimonials_with_dates = []
    for i, testimonial in enumerate(selected_testimonials):
        random.seed(seed + i + 1000)  # Semilla diferente al de página testimonios
        days_ago = random.randint(1, 30)
        display_date = today - timedelta(days=days_ago)
        
        if days_ago == 1:
            time_ago = "Hace 1 día"
        elif days_ago < 7:
            time_ago = f"Hace {days_ago} días"
        elif days_ago < 14:
            time_ago = "Hace 1 semana"
        elif days_ago < 30:
            weeks = days_ago // 7
            time_ago = f"Hace {weeks} semanas"
        else:
            time_ago = "Hace 1 mes"
        
        testimonial_dict = dict(testimonial)
        testimonial_dict['time_ago'] = time_ago
        testimonials_with_dates.append(testimonial_dict)
    
    # Obtener tema configurado con manejo de errores
    try:
        tema = obtener_configuracion('tema_principal', 'original')
    except Exception as e:
        print(f"Error al obtener tema: {e}")
        tema = 'original'
    
    # Lógica inteligente de temas según el mes y día (con manejo de errores)
    try:
        mes_actual = today.month
        dia_actual = today.day
        
        # Auto-activación especial por fecha
        if mes_actual == 1 and 1 <= dia_actual <= 10:
            # 1–10 de Enero: Año Nuevo
            if tema in ('original', 'navidad'):
                if actualizar_configuracion('tema_principal', 'ano_nuevo'):
                    tema = 'ano_nuevo'
        elif mes_actual == 2 and dia_actual == 14:
            # 14 de Febrero: San Valentín (reemplaza Mes de la Patria ese día)
            if tema != 'san_valentin':
                if actualizar_configuracion('tema_principal', 'san_valentin'):
                    tema = 'san_valentin'
        elif mes_actual == 2 and tema in ('original', 'navidad', 'ano_nuevo'):
            # Resto de Febrero: activar Mes de la Patria
            if actualizar_configuracion('tema_principal', 'mes_patria'):
                tema = 'mes_patria'
        elif mes_actual == 3 and tema == 'original':
            # Marzo: activar Mes de la Mujer
            if actualizar_configuracion('tema_principal', 'mes_mujer'):
                tema = 'mes_mujer'
        elif mes_actual == 10 and tema == 'original':
            # Octubre: activar Cáncer de Mama
            if actualizar_configuracion('tema_principal', 'cancer_mama'):
                tema = 'cancer_mama'
        elif mes_actual == 12 and 10 <= dia_actual <= 30 and tema == 'original':
            # 10–30 de Diciembre: Navidad
            if actualizar_configuracion('tema_principal', 'navidad'):
                tema = 'navidad'
        
        # Auto-desactivación al terminar el período (NO borrar si el admin prueba fuera de temporada)
        elif mes_actual == 1 and dia_actual >= 11 and tema in ('ano_nuevo', 'navidad'):
            if actualizar_configuracion('tema_principal', 'original'):
                tema = 'original'
        elif mes_actual == 2 and dia_actual == 15 and tema == 'san_valentin':
            # 15 de Febrero: volver a Mes de la Patria
            if actualizar_configuracion('tema_principal', 'mes_patria'):
                tema = 'mes_patria'
        elif mes_actual == 3 and tema == 'mes_patria':
            # Marzo: desactivar Mes de la Patria y activar Mes de la Mujer
            if actualizar_configuracion('tema_principal', 'mes_mujer'):
                tema = 'mes_mujer'
        elif mes_actual == 4 and tema == 'mes_mujer':
            # Abril: desactivar Mes de la Mujer
            if actualizar_configuracion('tema_principal', 'original'):
                tema = 'original'
        elif mes_actual == 11 and tema == 'cancer_mama':
            # Noviembre: desactivar Cáncer de Mama
            if actualizar_configuracion('tema_principal', 'original'):
                tema = 'original'
        elif mes_actual == 12 and dia_actual >= 31 and tema == 'navidad':
            # 31 de Diciembre: quitar Navidad
            if actualizar_configuracion('tema_principal', 'original'):
                tema = 'original'
    except Exception as e:
        print(f"Error en lógica de temas: {e}")
        # Si hay error, usar tema por defecto
        tema = 'original'
    
    return render_template('index.html', 
                         services=services, 
                         testimonials=testimonials_with_dates,
                         tema=tema,
                         ano_actual=today.year)

@app.route('/index-v2')
def index_v2():
    """Página principal - Versión refrescante"""
    from datetime import datetime, timedelta
    import random
    
    conn = get_db_connection()
    services = conn.execute('SELECT * FROM services WHERE active = 1 LIMIT 6').fetchall()
    all_testimonials = conn.execute('SELECT * FROM testimonials WHERE approved = 1').fetchall()
    conn.close()
    
    # Rotación diaria de testimonios
    today = datetime.now()
    seed = today.timetuple().tm_yday
    random.seed(seed)
    
    testimonials_list = list(all_testimonials)
    random.shuffle(testimonials_list)
    selected_testimonials = testimonials_list[:3]  # Mostrar 3 en inicio
    
    # Asignar fechas dinámicas
    testimonials_with_dates = []
    for i, testimonial in enumerate(selected_testimonials):
        random.seed(seed + i + 1000)  # Semilla diferente
        days_ago = random.randint(1, 30)
        display_date = today - timedelta(days=days_ago)
        
        if days_ago == 1:
            time_ago = "Hace 1 día"
        elif days_ago < 7:
            time_ago = f"Hace {days_ago} días"
        elif days_ago < 14:
            time_ago = "Hace 1 semana"
        elif days_ago < 30:
            weeks = days_ago // 7
            time_ago = f"Hace {weeks} semanas"
        else:
            time_ago = "Hace 1 mes"
        
        testimonial_dict = dict(testimonial)
        testimonial_dict['time_ago'] = time_ago
        testimonials_with_dates.append(testimonial_dict)
    
    return render_template('index_v2.html', 
                         services=services, 
                         testimonials=testimonials_with_dates)

@app.route('/old-index')
def old_index():
    """Página principal original - Backup"""
    from datetime import datetime, timedelta
    import random
    
    conn = get_db_connection()
    services = conn.execute('SELECT * FROM services WHERE active = 1 LIMIT 6').fetchall()
    all_testimonials = conn.execute('SELECT * FROM testimonials WHERE approved = 1').fetchall()
    conn.close()
    
    # Rotación diaria de testimonios
    today = datetime.now()
    seed = today.timetuple().tm_yday
    random.seed(seed)
    
    testimonials_list = list(all_testimonials)
    random.shuffle(testimonials_list)
    selected_testimonials = testimonials_list[:3]  # Mostrar 3 en inicio
    
    # Asignar fechas dinámicas
    testimonials_with_dates = []
    for i, testimonial in enumerate(selected_testimonials):
        random.seed(seed + i + 1000)  # Semilla diferente al de página testimonios
        days_ago = random.randint(1, 30)
        display_date = today - timedelta(days=days_ago)
        
        if days_ago == 1:
            time_ago = "Hace 1 día"
        elif days_ago < 7:
            time_ago = f"Hace {days_ago} días"
        elif days_ago < 14:
            time_ago = "Hace 1 semana"
        elif days_ago < 30:
            weeks = days_ago // 7
            time_ago = f"Hace {weeks} semanas"
        else:
            time_ago = "Hace 1 mes"
        
        testimonial_dict = dict(testimonial)
        testimonial_dict['time_ago'] = time_ago
        testimonial_dict['formatted_date'] = display_date.strftime('%d/%m/%Y')
        testimonials_with_dates.append(testimonial_dict)
    
    return render_template('index.html', services=services, testimonials=testimonials_with_dates)

@app.route('/servicios')
def services():
    """Página de servicios"""
    conn = get_db_connection()
    services = conn.execute('SELECT * FROM services WHERE active = 1').fetchall()
    conn.close()
    
    return render_template(
        'services.html', services=services,
        GYNECOLOGY_SERVICES=contenido_sitio.SERVICIOS_GINECOLOGIA,
        OBSTETRICS_SERVICES=contenido_sitio.SERVICIOS_OBSTETRICIA,
        AESTHETIC_HIGHLIGHTS=contenido_sitio.SERVICIOS_ESTETICOS,
    )

@app.route('/test-icons')
def test_icons():
    """Test de iconos Font Awesome"""
    return render_template('test_icons.html')

@app.route('/test-simple')
def test_simple():
    """Test sin base de datos"""
    return "<h1>✅ SERVIDOR FUNCIONANDO</h1><p>Si ves esto, el servidor Flask está OK</p>"

@app.route('/tratamientos-esteticos')
def aesthetic_treatments():
    """Página de Tratamientos Estéticos Ginecológicos (no en menú)"""
    conn = get_db_connection()
    treatments = conn.execute('SELECT * FROM aesthetic_treatments ORDER BY id').fetchall()
    conn.close()
    # Tratamientos retirados de la web (siguen en la base de datos)
    _ocultos = ('bartolinitis',)
    treatments = [t for t in treatments
                  if not str(t['name'] or '').strip().lower().startswith(_ocultos)]
    
    return render_template('tratamientos-esteticos.html', treatments=treatments)

@app.route('/sobre-mi')
def about():
    """Página sobre la doctora"""
    return render_template('about.html')

@app.route('/ginecologa-santo-domingo')
def seo_ginecologa_santo_domingo():
    """Landing SEO para búsqueda amplia en Santo Domingo"""
    _, physician_opening_hours_spec = preparar_horario_landing_seo()
    return render_template(
        'seo_ginecologa_santo_domingo.html',
        physician_opening_hours_spec=physician_opening_hours_spec,
    )

@app.route('/ginecologo-zona-oriental')
def seo_ginecologo_zona_oriental():
    """Landing SEO para Zona Oriental (Santo Domingo Este)"""
    return redirect(url_for('seo_ginecologa_santo_domingo'), code=301)

@app.route('/control-embarazo')
def seo_control_embarazo():
    """Landing SEO para control de embarazo / control prenatal"""
    return render_template('seo_control_embarazo.html')

@app.route('/chequeo-ginecologico')
def seo_chequeo_ginecologico():
    """Landing SEO para chequeo ginecológico"""
    return render_template('seo_chequeo_ginecologico.html')

@app.route('/ginecologa-ars-santo-domingo')
def seo_ginecologa_ars():
    """Landing SEO: ARS / seguros médicos aceptados"""
    return render_template('seo_ginecologa_ars.html', ARS_ACEPTADAS=contenido_sitio.ARS_ACEPTADAS)

@app.route('/primera-consulta-ginecologica')
def seo_primera_consulta():
    """Landing SEO: primera consulta ginecológica"""
    return render_template('seo_primera_consulta.html')

@app.route('/jinekolojis-santo-domingo')
def seo_jinekolojis_santo_domingo():
    """Landing en kreyòl ayisyen (público haitiano en RD)"""
    return render_template('seo_jinekolojis_santo_domingo.html')

@app.route('/testimonios')
def testimonials():
    """Página de testimonios con rotación diaria y fechas dinámicas"""
    from datetime import datetime, timedelta
    import random
    
    conn = get_db_connection()
    
    # Obtener TODOS los testimonios
    all_testimonials = conn.execute('SELECT * FROM testimonials WHERE approved = 1').fetchall()
    conn.close()
    
    # Usar el día del año como semilla para rotación consistente por día
    today = datetime.now()
    seed = today.timetuple().tm_yday  # Día del año (1-365)
    random.seed(seed)
    
    # Mezclar los testimonios de forma consistente para el día
    testimonials_list = list(all_testimonials)
    random.shuffle(testimonials_list)
    
    # Tomar 9 testimonios para mostrar (cambian cada día)
    selected_testimonials = testimonials_list[:9]
    
    # Asignar fechas aleatorias de los últimos 30 días a cada testimonio
    testimonials_with_dates = []
    for i, testimonial in enumerate(selected_testimonials):
        # Generar fecha aleatoria entre 1 y 30 días atrás (consistente para el día)
        random.seed(seed + i)  # Semilla única para cada testimonio
        days_ago = random.randint(1, 30)
        display_date = today - timedelta(days=days_ago)
        
        # Calcular texto "hace X días/semanas"
        if days_ago == 1:
            time_ago = "Hace 1 día"
        elif days_ago < 7:
            time_ago = f"Hace {days_ago} días"
        elif days_ago < 14:
            time_ago = "Hace 1 semana"
        elif days_ago < 30:
            weeks = days_ago // 7
            time_ago = f"Hace {weeks} semanas"
        else:
            time_ago = "Hace 1 mes"
        
        # Convertir Row a dict y agregar información de fecha
        testimonial_dict = dict(testimonial)
        testimonial_dict['display_date'] = display_date.strftime('%Y-%m-%d')
        testimonial_dict['time_ago'] = time_ago
        testimonial_dict['formatted_date'] = display_date.strftime('%d/%m/%Y')
        
        testimonials_with_dates.append(testimonial_dict)
    
    # Ordenar por fecha más reciente primero
    testimonials_with_dates.sort(key=lambda x: x['display_date'], reverse=True)
    
    return render_template('testimonials.html', testimonials=testimonials_with_dates)

# ============================================================================
# FUNCIONES DE ENVÍO DE EMAIL (RESEND / SENDGRID API)
# ============================================================================

def _email_from_header():
    """Formato From para APIs de email."""
    if EMAIL_FROM and '<' not in EMAIL_FROM:
        return f"Dra. Shirley Ramírez <{EMAIL_FROM}>"
    return EMAIL_FROM

def _prepare_attachment_bytes(attachment_data):
    if isinstance(attachment_data, BytesIO):
        attachment_data.seek(0)
        return attachment_data.read()
    return attachment_data

_ULTIMO_ENVIO_EMAIL = {'ok': None, 'detalle': ''}  # para la herramienta "Probar correo" del panel


def _anotar_envio_email(destino, asunto, ok, proveedor_id=None, detalle=''):
    """Guarda el resultado de cada envío (panel → Probar correo). Nunca rompe el envío si falla."""
    try:
        _preparar_tablas_nuevas()
        conn = get_db_connection()
        try:
            cur = conn.cursor()  # cursor directo: no duplicar '%' del detalle
            cur.execute('''INSERT INTO email_envios (destino, asunto, ok, proveedor_id, detalle)
                           VALUES (%s, %s, %s, %s, %s)''',
                        (str(destino or '')[:255], str(asunto or '')[:255], 1 if ok else 0,
                         (str(proveedor_id)[:120] if proveedor_id else None), str(detalle or '')[:2000]))
            conn.commit()
        finally:
            conn.close()
    except Exception as e:
        print(f"⚠️ No se pudo anotar el envío de correo: {e}")


def send_email_resend(to_email, subject, html_content, attachment_data=None, attachment_filename=None, reply_to=None):
    """Enviar email con Resend API."""
    _ULTIMO_ENVIO_EMAIL.update(ok=None, detalle='')
    try:
        if not RESEND_AVAILABLE:
            print("\n⚠️ Resend no está instalado. pip install resend")
            return False
        if not RESEND_API_KEY:
            print("\n⚠️ RESEND_API_KEY no configurada.")
            return False

        resend.api_key = RESEND_API_KEY
        params = {
            "from": _email_from_header(),
            "to": [to_email],
            "subject": subject,
            "html": html_content,
        }
        if reply_to:
            params["reply_to"] = reply_to
        elif EMAIL_FROM:
            params["reply_to"] = EMAIL_FROM
        if attachment_data and attachment_filename:
            file_data = _prepare_attachment_bytes(attachment_data)
            params["attachments"] = [{
                "filename": attachment_filename,
                "content": base64.b64encode(file_data).decode('ascii'),
            }]

        response = resend.Emails.send(params)
        email_id = response.get('id') if isinstance(response, dict) else getattr(response, 'id', None)
        if not email_id:
            print(f"\n❌ Resend no confirmó el envío. Respuesta: {response}")
            print(f"   📧 To: {to_email}")
            _ULTIMO_ENVIO_EMAIL.update(ok=False, detalle=f"Resend no devolvió id. Respuesta: {response}")
            _anotar_envio_email(to_email, subject, False, None, f"Resend no devolvió id. Respuesta: {response}")
            return False
        _ULTIMO_ENVIO_EMAIL.update(ok=True, detalle=f"Resend aceptó el correo (id: {email_id})")
        _anotar_envio_email(to_email, subject, True, email_id, 'Aceptado por Resend')
        print(f"✅ Email enviado con Resend (id: {email_id})")
        print(f"   📧 From: {_email_from_header()}")
        print(f"   📧 To: {to_email}")
        print(f"   📝 Subject: {subject}")
        return True
    except Exception as e:
        _ULTIMO_ENVIO_EMAIL.update(ok=False, detalle=f"{type(e).__name__}: {e}")
        _anotar_envio_email(to_email, subject, False, None, f"{type(e).__name__}: {e}")
        print(f"\n❌ Error al enviar email con Resend: {e}")
        print(f"   📧 From configurado: {_email_from_header()}")
        print(f"   📧 To: {to_email}")
        print("   💡 Verifica en Resend: dominio verificado y EMAIL_FROM del mismo dominio.")
        import traceback
        traceback.print_exc()
        return False

def send_email_sendgrid(to_email, subject, html_content, attachment_data=None, attachment_filename=None):
    """
    Enviar email usando SendGrid API (funciona en Railway donde SMTP está bloqueado)
    
    Args:
        to_email: Destinatario
        subject: Asunto del email
        html_content: Contenido HTML del email
        attachment_data: Datos del adjunto (BytesIO o bytes) - opcional
        attachment_filename: Nombre del archivo adjunto - opcional
    
    Returns:
        bool: True si se envió exitosamente, False si hubo error
    """
    try:
        # Verificaciones previas ANTES de intentar enviar
        if not SENDGRID_AVAILABLE:
            print("\n⚠️ SendGrid no está instalado. Emails deshabilitados.")
            print("   Instala con: pip install sendgrid")
            return False
            
        if not SENDGRID_API_KEY or SENDGRID_API_KEY == '':
            print("\n⚠️ SENDGRID_API_KEY no está configurada. Emails deshabilitados.")
            print("   Configura SENDGRID_API_KEY en Railway → Variables")
            print("   O establece EMAIL_CONFIGURED=false para deshabilitar emails")
            return False
        
        if len(SENDGRID_API_KEY) < 30 or not SENDGRID_API_KEY.startswith('SG.'):
            print("\n⚠️ SENDGRID_API_KEY parece inválida (debe empezar con 'SG.')")
            print("   Verifica la API Key en SendGrid: https://app.sendgrid.com/settings/api_keys")
            return False
        
        # Crear mensaje
        message = Mail(
            from_email=Email(EMAIL_FROM, "Dra. Shirley Ramírez - Ginecóloga"),
            to_emails=To(to_email),
            subject=subject,
            html_content=Content("text/html", html_content)
        )
        
        # Configurar Reply-To para mejorar deliverability
        message.reply_to = Email(EMAIL_FROM, "Dra. Shirley Ramírez")
        
        # Desactivar click tracking de SendGrid (evita URLs reescritas)
        message.tracking_settings = TrackingSettings()
        message.tracking_settings.click_tracking = ClickTracking(False, False)
        
        # Agregar adjunto si existe
        if attachment_data and attachment_filename:
            # Convertir BytesIO a bytes si es necesario
            if isinstance(attachment_data, BytesIO):
                attachment_data.seek(0)
                file_data = attachment_data.read()
            else:
                file_data = attachment_data
            
            # Codificar en base64
            encoded_file = base64.b64encode(file_data).decode()
            
            # Agregar adjunto
            attached_file = Attachment(
                FileContent(encoded_file),
                FileName(attachment_filename),
                FileType('application/pdf'),
                Disposition('attachment')
            )
            message.attachment = attached_file
        
        # Enviar
        sg = SendGridAPIClient(SENDGRID_API_KEY)
        response = sg.send(message)
        
        print(f"✅ Email enviado exitosamente (Status: {response.status_code})")
        print(f"   📧 To: {to_email}")
        print(f"   📝 Subject: {subject}")
        
        return True
        
    except Exception as e:
        error_str = str(e).lower()
        
        # Manejar errores específicos con mensajes claros
        if '401' in error_str or 'unauthorized' in error_str:
            print("\n" + "="*60)
            print("❌ ERROR: SENDGRID_API_KEY INVÁLIDA O EXPIRADA")
            print("="*60)
            print("La API Key de SendGrid no es válida.")
            print("\nSOLUCIÓN:")
            print("1. Ir a: https://app.sendgrid.com/settings/api_keys")
            print("2. Crear nueva API Key con Full Access")
            print("3. Copiar la key (empieza con SG.)")
            print("4. En Railway → Variables → SENDGRID_API_KEY → Pegar")
            print("\nO DESHABILITAR EMAILS:")
            print("Railway → Variables → Agregar: EMAIL_CONFIGURED = false")
            print("="*60 + "\n")
        elif '403' in error_str or 'forbidden' in error_str:
            print("\n⚠️ Error 403: API Key sin permisos suficientes")
            print("   Crea una nueva con 'Full Access'")
        else:
            print(f"\n❌ Error al enviar email: {e}")
            import traceback
            traceback.print_exc()
        
        return False

def send_email_api(to_email, subject, html_content, attachment_data=None, attachment_filename=None, reply_to=None):
    """Enviar email usando Resend (preferido) o SendGrid."""
    if EMAIL_PROVIDER == 'resend':
        return send_email_resend(to_email, subject, html_content, attachment_data, attachment_filename, reply_to=reply_to)
    if EMAIL_PROVIDER == 'sendgrid':
        return send_email_sendgrid(to_email, subject, html_content, attachment_data, attachment_filename)
    print("\n⚠️ Email no configurado. Define RESEND_API_KEY o SENDGRID_API_KEY.")
    return False

def enviar_email_pdf_pacientes(medico_email, medico_nombre, pdf_buffer, num_pacientes, total):
    """Enviar email con PDF adjunto de pacientes agregados usando SendGrid API
    También envía copia a todos los médicos facturadores
    """
    try:
        if not EMAIL_CONFIGURED:
            print("\n⚠️  Email no configurado. El PDF no se envió.")
            return False
        
        # Usar template estandarizado
        html = template_constancia_pdf(medico_nombre, num_pacientes, total)
        
        # Nombre del archivo
        filename = f'constancia_pacientes_{datetime.now().strftime("%Y%m%d_%H%M%S")}.pdf'
        
        # Enviar al médico principal
        success = send_email_api(
            to_email=medico_email,
            subject=f'📋 Constancia - {num_pacientes} Paciente(s) Pendiente(s) de Facturación',
            html_content=html,
            attachment_data=pdf_buffer,
            attachment_filename=filename
        )
        
        if success:
            print("\n" + "=" * 60)
            print("✅ EMAIL CON PDF ENVIADO EXITOSAMENTE")
            print("=" * 60)
            print(f"📧 Destinatario: {medico_email}")
            print(f"👨‍⚕️ Médico: {medico_nombre}")
            print(f"📋 Pacientes: {num_pacientes}")
            print(f"💰 Total: {total:,.2f}")
            print("=" * 60 + "\n")
            
            # NUEVO: Enviar copia a médicos facturadores
            try:
                conn = get_db_connection()
                medicos_facturadores = conn.execute('''
                    SELECT DISTINCT email, nombre 
                    FROM medicos 
                    WHERE activo = 1 AND factura = 1 AND email IS NOT NULL AND email != %s
                    ORDER BY nombre
                ''', (medico_email,)).fetchall()
                conn.close()
                
                # Enviar copia a cada médico facturador
                for med_fac in medicos_facturadores:
                    if med_fac['email']:
                        # Crear nueva copia del buffer para cada email
                        pdf_copia = BytesIO(pdf_buffer.getvalue())
                        
                        # Enviar copia (sin esperar resultado)
                        threading.Thread(target=send_email_api, args=(
                            med_fac['email'],
                            f'📋 [Copia] Constancia - {num_pacientes} Paciente(s) - {medico_nombre}',
                            html,
                            pdf_copia,
                            filename
                        )).start()
                        
                        print(f"📤 Copia enviada a: {med_fac['nombre']} ({med_fac['email']})")
            except Exception as e:
                print(f"⚠️ Error al enviar copias a médicos: {e}")
                # No fallar si las copias no se envían
        
        return success
        
    except Exception as e:
        print("\n" + "=" * 60)
        print("❌ ERROR AL ENVIAR EMAIL CON PDF")
        print("=" * 60)
        print(f"Error: {e}")
        print("\nEl PDF se descargó correctamente, pero no se envió el email.")
        print("=" * 60 + "\n")
        return False

def enviar_email_notificacion(name, email, phone, subject, message):
    """Enviar email de notificación a la doctora usando SendGrid API"""
    try:
        # Verificar configuración de email
        if not EMAIL_CONFIGURED:
            print("\n⚠️  CONFIGURACIÓN DE EMAIL NECESARIA")
            print("=" * 60)
            print("Para recibir emails, configura RESEND_API_KEY (recomendado) o SENDGRID_API_KEY")
            print("=" * 60)
            print("\nPor ahora, el mensaje se guardó en la base de datos.")
            print("=" * 60 + "\n")
            return False
        
        # Usar template estandarizado
        html = template_contacto(name, email, phone, subject, message)
        
        # Enviar usando SendGrid API
        success = send_email_api(
            to_email=EMAIL_DESTINATARIO,
            subject=f'🔔 Nuevo mensaje: {subject}',
            html_content=html,
            reply_to=email,
        )
        
        if success:
            print(f"✅ Notificación enviada a {EMAIL_DESTINATARIO}")
        
        return success
        
    except Exception as e:
        print(f"❌ ERROR AL ENVIAR EMAIL: {e}")
        print("\nEl mensaje se guardó en la base de datos.")
        import traceback
        traceback.print_exc()
        return False

def enviar_email_recuperacion(email, nombre, link_recuperacion):
    """Enviar email de recuperación de contraseña usando SendGrid API"""
    try:
        if not EMAIL_CONFIGURED:
            print("⚠️  No se puede enviar email de recuperación: Email no configurado")
            return False
        
        # Usar template estandarizado
        html = template_recuperacion(nombre, link_recuperacion)
        
        # Enviar con SendGrid API
        success = send_email_api(
            to_email=email,
            subject='🔐 Recuperación de Contraseña - Panel Administrativo',
            html_content=html
        )
        
        if success:
            print(f"✅ Email de recuperación enviado a {email}")
        
        return success
        
    except Exception as e:
        print(f"❌ Error al enviar email de recuperación: {e}")
        return False

def enviar_email_cita(first_name, last_name, email, phone, appointment_date, appointment_time, appointment_type, medical_insurance, emergency_datetime, reason, appointment_id=None):
    """Enviar email de notificación de cita a la doctora (con enlaces para confirmar/cancelar)."""
    try:
        # Verificar configuración
        if not EMAIL_CONFIGURED:
            print("\n⚠️  Email no configurado. La cita se guardó en la base de datos.")
            return False
        
        # Preparar datos para el template
        fecha = emergency_datetime if appointment_type == "emergencia" else appointment_date
        hora = appointment_time if appointment_type != "emergencia" else None
        tipo_cita = f"{appointment_type or 'Consulta'} {'(EMERGENCIA)' if appointment_type == 'emergencia' else ''}".strip()
        seguro = medical_insurance if medical_insurance else "No especificado"
        motivo = reason if reason else "No especificado"

        confirm_url = cancel_url = None
        if appointment_id:
            base = _canonical_base_url()
            with app.app_context():
                # Sin /en ni /ht aunque la cita se haya pedido en otro idioma: la doctora usa el panel en español
                confirm_url = f"{base}{_ruta_sin_idioma('cita_accion_email', token=_cita_accion_token(appointment_id, 'confirmed'))}"
                cancel_url = f"{base}{_ruta_sin_idioma('cita_accion_email', token=_cita_accion_token(appointment_id, 'cancelled'))}"

        # Usar template estandarizado
        html = template_cita(
            first_name, last_name, email if email else "No proporcionado", 
            phone, fecha, hora if hora else "URGENTE", tipo_cita, 
            seguro, emergency_datetime if appointment_type == "emergencia" else None, motivo,
            confirm_url=confirm_url, cancel_url=cancel_url,
        )
        
        # Enviar usando SendGrid API
        success = send_email_api(
            to_email=EMAIL_DESTINATARIO,
            subject=f'Nueva solicitud de cita — {first_name} {last_name}',
            html_content=html,
            reply_to=email if email else None,
        )
        
        if success:
            print(f"✅ Notificación de cita enviada a {EMAIL_DESTINATARIO}")
        
        return success
        
    except Exception as e:
        print(f"❌ ERROR AL ENVIAR EMAIL DE CITA: {e}")
        print("\nLa cita se guardó en la base de datos.")
        import traceback
        traceback.print_exc()
        return False

def _cita_accion_token(appointment_id, action):
    """Token firmado para confirmar/cancelar cita desde el correo (válido 14 días)."""
    from itsdangerous import URLSafeTimedSerializer
    s = URLSafeTimedSerializer(app.secret_key, salt='cita-accion-email-v1')
    return s.dumps({'id': int(appointment_id), 'a': action})

def _cita_accion_from_token(token, max_age=14 * 24 * 3600):
    from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
    s = URLSafeTimedSerializer(app.secret_key, salt='cita-accion-email-v1')
    try:
        data = s.loads(token, max_age=max_age)
        appointment_id = int(data.get('id'))
        action = (data.get('a') or '').strip().lower()
        if action not in ('confirmed', 'cancelled'):
            return None, None
        return appointment_id, action
    except SignatureExpired:
        return None, 'expired'
    except (BadSignature, TypeError, ValueError):
        return None, None

def aplicar_accion_cita_desde_email(appointment_id, action):
    """
    Confirmar o cancelar cita desde enlace del correo.
    Notifica al paciente si el estado cambia.
    """
    conn = get_db_connection()
    appointment = conn.execute(
        'SELECT * FROM appointments WHERE id = %s',
        (appointment_id,)
    ).fetchone()
    if not appointment:
        conn.close()
        return {'ok': False, 'error': 'not_found', 'appointment': None}

    current = (appointment.get('status') or 'pending').strip().lower()
    if current == action:
        conn.close()
        return {'ok': True, 'error': None, 'appointment': appointment, 'already': True, 'status': action}

    if current in ('completed',) and action == 'confirmed':
        conn.close()
        return {'ok': False, 'error': 'already_completed', 'appointment': appointment, 'status': current}

    conn.execute(
        'UPDATE appointments SET status = %s WHERE id = %s',
        (action, appointment_id)
    )
    conn.commit()
    conn.close()

    appointment = dict(appointment)
    appointment['status'] = action

    email_paciente = (appointment.get('email') or '').strip().lower()
    if email_paciente:
        fecha = appointment.get('appointment_date') or appointment.get('emergency_datetime')
        hora = appointment.get('appointment_time')
        enviar_email_confirmacion_cita(
            email_paciente,
            appointment.get('first_name') or '',
            appointment.get('last_name') or '',
            fecha,
            hora,
            appointment.get('appointment_type') or 'consulta',
            action,
            appointment.get('reason'),
            appointment_id=appointment_id,
        )

    return {'ok': True, 'error': None, 'appointment': appointment, 'already': False, 'status': action}
def _formato_fecha_hora_cita(fecha, hora):
    """Normalizar fecha/hora (str, date, time, timedelta) para templates de email."""
    from datetime import date, datetime, time, timedelta

    fecha_fmt = None
    if fecha is not None and fecha != '':
        if isinstance(fecha, datetime):
            fecha_fmt = fecha.strftime('%d/%m/%Y')
        elif isinstance(fecha, date):
            fecha_fmt = fecha.strftime('%d/%m/%Y')
        else:
            s = str(fecha).strip()
            if 'T' in s:
                s = s.split('T')[0]
            if len(s) >= 10 and s[4] == '-' and s[7] == '-':
                try:
                    fecha_fmt = datetime.strptime(s[:10], '%Y-%m-%d').strftime('%d/%m/%Y')
                except ValueError:
                    fecha_fmt = s[:10]
            else:
                fecha_fmt = s

    hora_fmt = None
    if hora is not None and hora != '':
        if isinstance(hora, time):
            hora_fmt = hora.strftime('%H:%M')
        elif isinstance(hora, timedelta):
            total = int(hora.total_seconds())
            h, rem = divmod(total, 3600)
            m = rem // 60
            hora_fmt = f'{h:02d}:{m:02d}'
        elif isinstance(hora, datetime):
            hora_fmt = hora.strftime('%H:%M')
        else:
            s = str(hora).strip()
            if 'T' in s and len(s) >= 16:
                hora_fmt = s[11:16]
            elif len(s) >= 5 and s[2] == ':':
                hora_fmt = s[:5]
            else:
                hora_fmt = s

    return fecha_fmt, hora_fmt


# Notas internas que se guardan en el motivo de la cita (para la doctora, no para la paciente)
NOTAS_IDIOMA_CITA = {'en': 'IDIOMA: pidió la cita en INGLÉS.', 'ht': 'IDIOMA: pidió la cita en KREYÒL.'}
NOTA_SIN_VERIFICAR_CITA = 'SIN VERIFICACIÓN ANTI-ROBOTS: confirmar por teléfono antes de darla por buena.'
MOTIVO_CITA_CHAT = 'Solicitada por el chat (Sofía)'


def _idioma_y_motivo_paciente(motivo):
    """Del motivo guardado en la cita: (idioma de la paciente, motivo sin las notas internas)."""
    texto = (motivo or '').strip()
    idioma = 'es'
    for codigo, nota in NOTAS_IDIOMA_CITA.items():
        if nota in texto:
            idioma = codigo
            texto = texto.replace(nota, '')
    for nota in (NOTA_SIN_VERIFICAR_CITA, MOTIVO_CITA_CHAT):
        texto = texto.replace(nota, '')
    texto = ' '.join(texto.split())
    return idioma, (texto or None)


def _fecha_hora_correo(fecha_fmt, hora_fmt, idioma):
    """En inglés: 'Jan 10, 2027' y '3:00 PM'. En español y kreyòl se quedan como 10/01/2027 y 15:00."""
    if idioma != 'en':
        return fecha_fmt, hora_fmt
    from datetime import datetime
    if fecha_fmt:
        try:
            d = datetime.strptime(fecha_fmt, '%d/%m/%Y')
            meses = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')
            fecha_fmt = f"{meses[d.month - 1]} {d.day}, {d.year}"
        except ValueError:
            pass
    if hora_fmt:
        try:
            h = datetime.strptime(hora_fmt[:5], '%H:%M')
            hora_fmt = f"{h.hour % 12 or 12}:{h.minute:02d} {'PM' if h.hour >= 12 else 'AM'}"
        except ValueError:
            pass
    return fecha_fmt, hora_fmt

def _es_paciente_nuevo_por_email(email, exclude_appointment_id=None, conn=None):
    """True si ese correo no tiene otras citas registradas (paciente nuevo)."""
    email_n = (email or '').strip().lower()
    if not email_n:
        return None
    own_conn = conn is None
    if own_conn:
        conn = get_db_connection()
    try:
        if exclude_appointment_id:
            row = conn.execute(
                '''SELECT COUNT(*) AS c FROM appointments
                   WHERE LOWER(TRIM(email)) = %s AND id != %s''',
                (email_n, exclude_appointment_id),
            ).fetchone()
        else:
            row = conn.execute(
                '''SELECT COUNT(*) AS c FROM appointments
                   WHERE LOWER(TRIM(email)) = %s''',
                (email_n,),
            ).fetchone()
        total = int((row.get('c') if isinstance(row, dict) else (row[0] if row else 0)) or 0)
        return total == 0
    finally:
        if own_conn:
            conn.close()


def _anotar_tipo_paciente(appointments, conn):
    """Agrega is_new_patient a cada cita (True=nuevo, False=existente, None=sin email).

    Nuevo = ese correo solo aparece en esta cita (sin historial previo).
    """
    items = [dict(ap) for ap in (appointments or [])]
    emails = sorted({
        (it.get('email') or '').strip().lower()
        for it in items
        if (it.get('email') or '').strip()
    })
    counts = {}
    if emails:
        placeholders = ','.join(['%s'] * len(emails))
        rows = conn.execute(
            f'''SELECT LOWER(TRIM(email)) AS e, COUNT(*) AS c
                FROM appointments
                WHERE email IS NOT NULL AND TRIM(email) != ''
                  AND LOWER(TRIM(email)) IN ({placeholders})
                GROUP BY LOWER(TRIM(email))''',
            tuple(emails),
        ).fetchall() or []
        for r in rows:
            if isinstance(r, dict):
                counts[(r.get('e') or '').strip().lower()] = int(r.get('c') or 0)
            else:
                counts[(r[0] or '').strip().lower()] = int(r[1] or 0)

    for item in items:
        email_n = (item.get('email') or '').strip().lower()
        if not email_n:
            item['is_new_patient'] = None
        else:
            # total==1 → solo esta cita → nuevo; total>1 → ya vino antes
            item['is_new_patient'] = counts.get(email_n, 1) <= 1
    return items


def enviar_email_confirmacion_cita(
    paciente_email, nombre, apellido, fecha, hora, tipo, estatus,
    motivo=None, appointment_id=None, force=False,
    fecha_anterior=None, hora_anterior=None, idioma=None,
):
    """Enviar email de confirmación de cambio de estatus de cita al paciente (Resend/SendGrid).

    Anti-duplicados: no reenvía el mismo estatus para la misma cita en 24 h (salvo force=True).
    Idioma: el que se pase, o el de la nota "IDIOMA: ..." del motivo (citas pedidas en inglés o kreyòl).
    Las notas internas del motivo no se le muestran a la paciente.
    """
    try:
        idioma_motivo, motivo = _idioma_y_motivo_paciente(motivo)
        idioma = idioma if idioma in ASUNTOS_CITA_PACIENTE else idioma_motivo
        paciente_email = (paciente_email or '').strip().lower()
        estatus = (estatus or '').strip().lower()
        tipo = tipo or 'Consulta'
        print(f"\n📧 Confirmación cita → paciente: {paciente_email or '(vacío)'} | estatus: {estatus} | cita_id: {appointment_id}")

        if not EMAIL_CONFIGURED:
            print("⚠️ Email no configurado. Configura RESEND_API_KEY o SENDGRID_API_KEY en Railway.")
            return False

        if not paciente_email:
            print("⚠️ El paciente no tiene email registrado — no se puede enviar confirmación.")
            return False

        if not force and _ya_se_envio_email_cita(appointment_id, paciente_email, estatus):
            print(f"⏭️ Omitido email duplicado ({estatus}) para {paciente_email} cita={appointment_id}")
            _anotar_envio_email(paciente_email, f'(cita {appointment_id} · {estatus})', False, None,
                                'NO se envió: el sistema creyó que ya se había enviado antes (anti-duplicados).')
            return True  # tratado como éxito: ya se notificó

        fecha_fmt, hora_fmt = _fecha_hora_correo(*_formato_fecha_hora_cita(fecha, hora), idioma)
        fecha_ant_fmt, hora_ant_fmt = _fecha_hora_correo(*_formato_fecha_hora_cita(fecha_anterior, hora_anterior), idioma)
        tipo_fmt = (tipo or 'consulta').strip()
        es_nuevo = _es_paciente_nuevo_por_email(paciente_email, exclude_appointment_id=appointment_id)

        asuntos = ASUNTOS_CITA_PACIENTE.get(idioma) or ASUNTOS_CITA_PACIENTE['es']
        clave_asunto = 'confirmed_nuevo' if (estatus == 'confirmed' and es_nuevo) else estatus

        html = template_confirmacion_cita(
            nombre, apellido, fecha_fmt, hora_fmt, tipo_fmt, estatus, motivo,
            review_url=GOOGLE_REVIEW_URL if estatus == 'completed' else None,
            es_nuevo=bool(es_nuevo),
            fecha_anterior=fecha_ant_fmt if fecha_anterior else None,
            hora_anterior=hora_ant_fmt if hora_anterior else None,
            idioma=idioma,
        )
        subject = asuntos.get(clave_asunto) or asuntos.get('otro') or 'Actualización de tu cita — Dra. Shirley Ramírez'

        success = send_email_api(
            to_email=paciente_email,
            subject=subject,
            html_content=html,
            reply_to=EMAIL_FROM,
        )
        if not success and estatus == 'pending':
            print("   🔁 Reintentando envío al paciente (solicitud de cita)...")
            import time
            time.sleep(1.5)
            success = send_email_api(
                to_email=paciente_email,
                subject=subject,
                html_content=html,
                reply_to=EMAIL_FROM,
            )

        if success:
            _registrar_email_cita_enviado(appointment_id, paciente_email, estatus)
            print(f"✅ Confirmación de cita enviada a {paciente_email} ({nombre} {apellido}) — {estatus}")
        else:
            print(f"⚠️ Cita actualizada pero email NO enviado a {paciente_email}")

        return success

    except Exception as e:
        print(f"❌ ERROR AL ENVIAR EMAIL DE CONFIRMACIÓN: {e}")
        import traceback
        traceback.print_exc()
        return False

_EMAIL_LOG_SCHEMA_READY = False

def _ensure_appointment_email_log():
    global _EMAIL_LOG_SCHEMA_READY
    if _EMAIL_LOG_SCHEMA_READY:
        return True
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(adapt_sql_for_database('''
            CREATE TABLE IF NOT EXISTS appointment_email_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                appointment_id INT NULL,
                email VARCHAR(255) NOT NULL,
                estatus VARCHAR(50) NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        '''))
        try:
            cursor.execute('CREATE INDEX idx_appt_email_log_appt ON appointment_email_log (appointment_id, estatus)')
        except Exception:
            pass
        try:
            cursor.execute('CREATE INDEX idx_appt_email_log_email ON appointment_email_log (email, estatus, created_at)')
        except Exception:
            pass
        conn.commit()
        conn.close()
        _EMAIL_LOG_SCHEMA_READY = True
        return True
    except Exception as e:
        print(f"⚠️ No se pudo preparar appointment_email_log: {e}")
        return False

def _ya_se_envio_email_cita(appointment_id, email, estatus, horas=24):
    """True si ya se envió el mismo estatus para esa cita (o email) en las últimas N horas."""
    if not _ensure_appointment_email_log():
        return False
    email_n = (email or '').strip().lower()
    estatus_n = (estatus or '').strip().lower()
    if not email_n or not estatus_n:
        return False
    try:
        from datetime import datetime, timedelta
        cutoff = datetime.utcnow() - timedelta(hours=int(horas))
        conn = get_db_connection()
        if appointment_id:
            row = conn.execute('''
                SELECT id FROM appointment_email_log
                WHERE appointment_id = %s AND estatus = %s AND created_at >= %s
                LIMIT 1
            ''', (int(appointment_id), estatus_n, cutoff)).fetchone()
        else:
            row = conn.execute('''
                SELECT id FROM appointment_email_log
                WHERE email = %s AND estatus = %s AND appointment_id IS NULL AND created_at >= %s
                LIMIT 1
            ''', (email_n, estatus_n, cutoff)).fetchone()
        conn.close()
        return bool(row)
    except Exception as e:
        print(f"⚠️ Error consultando appointment_email_log: {e}")
        return False

def _registrar_email_cita_enviado(appointment_id, email, estatus):
    if not _ensure_appointment_email_log():
        return
    try:
        conn = get_db_connection()
        conn.execute('''
            INSERT INTO appointment_email_log (appointment_id, email, estatus)
            VALUES (%s, %s, %s)
        ''', (
            int(appointment_id) if appointment_id else None,
            (email or '').strip().lower(),
            (estatus or '').strip().lower(),
        ))
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"⚠️ Error registrando appointment_email_log: {e}")

# ============ RECORDATORIOS ANUALES (OPT-IN) ============
_FOLLOWUP_SCHEMA_READY = False

def _ensure_followup_schema():
    """Crear tabla de preferencias de recordatorio si no existe (Railway/gunicorn)."""
    global _FOLLOWUP_SCHEMA_READY
    if _FOLLOWUP_SCHEMA_READY:
        return True
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(adapt_sql_for_database('''
            CREATE TABLE IF NOT EXISTS patient_followup_prefs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email VARCHAR(255) NOT NULL,
                first_name TEXT,
                last_name TEXT,
                phone TEXT,
                annual_opt_in BOOLEAN DEFAULT 0,
                unsubscribed_at TIMESTAMP NULL,
                last_annual_sent_at TIMESTAMP NULL,
                annual_cycle_sent_count INT DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        '''))
        try:
            cursor.execute('CREATE UNIQUE INDEX idx_followup_prefs_email ON patient_followup_prefs (email)')
        except Exception:
            pass
        try:
            cursor.execute('SELECT annual_cycle_sent_count FROM patient_followup_prefs LIMIT 1')
        except Exception:
            cursor.execute('ALTER TABLE patient_followup_prefs ADD COLUMN annual_cycle_sent_count INT DEFAULT 0')
            print("✅ Columna 'annual_cycle_sent_count' agregada a patient_followup_prefs")
        conn.commit()
        conn.close()
        _FOLLOWUP_SCHEMA_READY = True
        return True
    except Exception as e:
        print(f"⚠️ No se pudo preparar patient_followup_prefs: {e}")
        return False

def _followup_token(email):
    """Token firmado para baja de recordatorios (sin expiración larga)."""
    from itsdangerous import URLSafeSerializer
    s = URLSafeSerializer(app.secret_key, salt='annual-reminder-unsub-v1')
    return s.dumps({'e': (email or '').strip().lower()})

def _followup_email_from_token(token):
    from itsdangerous import URLSafeSerializer, BadSignature
    s = URLSafeSerializer(app.secret_key, salt='annual-reminder-unsub-v1')
    try:
        data = s.loads(token)
        return (data.get('e') or '').strip().lower()
    except BadSignature:
        return None

def _parse_appointment_date(value):
    if not value:
        return None
    try:
        text = str(value).strip()[:10]
        return datetime.strptime(text, '%Y-%m-%d').date()
    except Exception:
        return None

def _as_date_value(value):
    """Normalizar datetime/date/str a date."""
    if not value:
        return None
    try:
        if isinstance(value, datetime):
            return value.date()
        if hasattr(value, 'year') and hasattr(value, 'month') and not isinstance(value, str):
            return value
        return datetime.strptime(str(value)[:10], '%Y-%m-%d').date()
    except Exception:
        return None

def _ciclo_recordatorio_count(pref, fecha_ultima):
    """
    Contador del ciclo actual (desde la última cita completada).
    Si hay una cita completada posterior al último envío, el ciclo se reinicia (0).
    """
    last_sent = _as_date_value(pref.get('last_annual_sent_at'))
    if not last_sent or (fecha_ultima and fecha_ultima > last_sent):
        return 0
    try:
        return int(pref.get('annual_cycle_sent_count') or 0)
    except Exception:
        return 0

def upsert_annual_reminder_opt_in(email, first_name, last_name, phone):
    """Guardar consentimiento de recordatorio anual (opt-in explícito)."""
    email_n = (email or '').strip().lower()
    if not email_n or not validate_email(email_n):
        return False
    if not _ensure_followup_schema():
        return False
    try:
        conn = get_db_connection()
        existing = conn.execute(
            'SELECT id FROM patient_followup_prefs WHERE email = %s',
            (email_n,)
        ).fetchone()
        if existing:
            conn.execute('''
                UPDATE patient_followup_prefs
                SET first_name = %s, last_name = %s, phone = %s,
                    annual_opt_in = 1, unsubscribed_at = NULL,
                    updated_at = CURRENT_TIMESTAMP
                WHERE email = %s
            ''', (first_name, last_name, phone, email_n))
        else:
            conn.execute('''
                INSERT INTO patient_followup_prefs
                (email, first_name, last_name, phone, annual_opt_in, unsubscribed_at, annual_cycle_sent_count)
                VALUES (%s, %s, %s, %s, 1, NULL, 0)
            ''', (email_n, first_name, last_name, phone))
        conn.commit()
        conn.close()
        print(f"✅ Opt-in recordatorio anual: {email_n}")
        return True
    except Exception as e:
        print(f"⚠️ Error guardando opt-in anual: {e}")
        return False

def unsubscribe_annual_reminder(email):
    email_n = (email or '').strip().lower()
    if not email_n:
        return False
    if not _ensure_followup_schema():
        return False
    try:
        conn = get_db_connection()
        conn.execute('''
            UPDATE patient_followup_prefs
            SET annual_opt_in = 0, unsubscribed_at = CURRENT_TIMESTAMP,
                updated_at = CURRENT_TIMESTAMP
            WHERE email = %s
        ''', (email_n,))
        conn.commit()
        conn.close()
        return True
    except Exception as e:
        print(f"⚠️ Error en baja de recordatorio: {e}")
        return False


def listar_opt_in_recordatorio_anual(hoy=None):
    """Todos los que marcaron el check (aunque aún no toque enviar)."""
    if not _ensure_followup_schema():
        return []
    hoy = hoy or obtener_fecha_rd()
    conn = get_db_connection()
    try:
        prefs = conn.execute('''
            SELECT email, first_name, last_name, phone, annual_opt_in,
                   unsubscribed_at, last_annual_sent_at, annual_cycle_sent_count,
                   updated_at, created_at
            FROM patient_followup_prefs
            WHERE annual_opt_in = 1
              AND unsubscribed_at IS NULL
              AND email IS NOT NULL AND email != ''
            ORDER BY COALESCE(updated_at, created_at) DESC, id DESC
        ''').fetchall() or []
    except Exception:
        prefs = conn.execute('''
            SELECT email, first_name, last_name, phone, annual_opt_in,
                   unsubscribed_at, last_annual_sent_at, annual_cycle_sent_count
            FROM patient_followup_prefs
            WHERE annual_opt_in = 1
              AND unsubscribed_at IS NULL
              AND email IS NOT NULL AND email != ''
            ORDER BY id DESC
        ''').fetchall() or []

    out = []
    for pref in prefs:
        email = (pref.get('email') or '').strip().lower()
        if not email:
            continue
        ultima = _ultima_cita_completada(conn, email)
        fecha_ult = None
        dias = None
        if ultima:
            fecha_raw = ultima.get('appointment_date') or ultima.get('emergency_datetime')
            fecha_ult = _parse_appointment_date(fecha_raw)
            if fecha_ult:
                dias = (hoy - fecha_ult).days

        tiene_futura = _tiene_cita_futura(conn, email, hoy)
        cycle_count = int(pref.get('annual_cycle_sent_count') or 0)

        if not fecha_ult:
            estado = 'Esperando cita completada'
        elif tiene_futura:
            estado = 'Tiene cita pendiente/confirmada'
        elif cycle_count >= ANNUAL_REMINDER_MAX_PER_CYCLE:
            estado = 'Ciclo cerrado (espera nueva cita completada)'
        elif cycle_count == 0 and dias is not None and dias < ANNUAL_REMINDER_MIN_DAYS:
            faltan = ANNUAL_REMINDER_MIN_DAYS - dias
            estado = f'Opt-in activo · faltan ~{faltan} días para 1.er aviso'
        elif cycle_count == 1 and dias is not None and dias < ANNUAL_REMINDER_EXTRA_DAYS:
            faltan = ANNUAL_REMINDER_EXTRA_DAYS - dias
            estado = f'Ya recibió 1.er aviso · faltan ~{faltan} días para extra'
        else:
            estado = 'Elegible para envío ahora'

        out.append({
            'email': email,
            'first_name': (ultima or {}).get('first_name') or pref.get('first_name') or '',
            'last_name': (ultima or {}).get('last_name') or pref.get('last_name') or '',
            'phone': (ultima or {}).get('phone') or pref.get('phone') or '',
            'fecha_ultima': fecha_ult,
            'dias_desde_ultima': dias,
            'estado': estado,
            'cycle_count': cycle_count,
            'last_annual_sent_at': pref.get('last_annual_sent_at'),
            'opt_in_at': pref.get('updated_at') or pref.get('created_at'),
        })
    conn.close()
    return out


def _ultima_cita_completada(conn, email):
    row = conn.execute('''
        SELECT id, first_name, last_name, phone, appointment_date, emergency_datetime
        FROM appointments
        WHERE LOWER(email) = %s AND status = 'completed'
        ORDER BY COALESCE(appointment_date, LEFT(emergency_datetime, 10)) DESC, id DESC
        LIMIT 1
    ''', (email,)).fetchone()
    return row

def _tiene_cita_futura(conn, email, hoy):
    hoy_s = hoy.strftime('%Y-%m-%d')
    row = conn.execute('''
        SELECT id FROM appointments
        WHERE LOWER(email) = %s
          AND status IN ('pending', 'confirmed')
          AND (
            (appointment_date IS NOT NULL AND appointment_date >= %s)
            OR (emergency_datetime IS NOT NULL AND LEFT(emergency_datetime, 10) >= %s)
          )
        LIMIT 1
    ''', (email, hoy_s, hoy_s)).fetchone()
    return bool(row)

def listar_candidatas_recordatorio_anual(hoy=None):
    """
    Elegibles:
    - 1.er aviso ~11 meses (cycle_count 0)
    - 1 extra ~13 meses si no agendó (cycle_count 1)
    - Luego silencio hasta una nueva cita completada
    """
    if not _ensure_followup_schema():
        return []
    hoy = hoy or obtener_fecha_rd()
    conn = get_db_connection()
    prefs = conn.execute('''
        SELECT email, first_name, last_name, phone, last_annual_sent_at, annual_cycle_sent_count
        FROM patient_followup_prefs
        WHERE annual_opt_in = 1
          AND unsubscribed_at IS NULL
          AND email IS NOT NULL AND email != ''
    ''').fetchall()

    candidatas = []
    for pref in prefs:
        email = (pref.get('email') or '').strip().lower()
        if not email:
            continue
        if _tiene_cita_futura(conn, email, hoy):
            continue
        ultima = _ultima_cita_completada(conn, email)
        if not ultima:
            continue
        fecha_raw = ultima.get('appointment_date') or ultima.get('emergency_datetime')
        fecha_ult = _parse_appointment_date(fecha_raw)
        if not fecha_ult:
            continue
        dias = (hoy - fecha_ult).days
        cycle_count = _ciclo_recordatorio_count(pref, fecha_ult)

        if cycle_count >= ANNUAL_REMINDER_MAX_PER_CYCLE:
            continue  # silencio hasta nueva cita completada

        if cycle_count == 0:
            if dias < ANNUAL_REMINDER_MIN_DAYS:
                continue
            tipo = 'primero'
            next_count = 1
        else:
            # cycle_count == 1 → único recordatorio extra
            if dias < ANNUAL_REMINDER_EXTRA_DAYS:
                continue
            tipo = 'extra'
            next_count = 2

        candidatas.append({
            'email': email,
            'first_name': ultima.get('first_name') or pref.get('first_name') or '',
            'last_name': ultima.get('last_name') or pref.get('last_name') or '',
            'phone': ultima.get('phone') or pref.get('phone') or '',
            'fecha_ultima': fecha_ult,
            'dias_desde_ultima': dias,
            'tipo': tipo,
            'next_count': next_count,
        })
        if len(candidatas) >= ANNUAL_REMINDER_BATCH_LIMIT:
            break
    conn.close()
    return candidatas

def enviar_recordatorio_anual(paciente):
    """Enviar recordatorio (1.er o extra) y actualizar contador del ciclo."""
    email = paciente['email']
    nombre = paciente['first_name']
    apellido = paciente['last_name']
    fecha_fmt = paciente['fecha_ultima'].strftime('%d/%m/%Y')
    es_extra = paciente.get('tipo') == 'extra'
    next_count = int(paciente.get('next_count') or 1)
    base = _canonical_base_url()
    cita_url = f"{base}{url_for('request_appointment')}"
    unsub_url = f"{base}{url_for('recordatorio_baja', token=_followup_token(email))}"
    html = template_recordatorio_anual(
        nombre, apellido, fecha_fmt, cita_url, unsub_url, es_extra=es_extra
    )
    subject = (
        'Un recordatorio amable sobre tu chequeo — Dra. Shirley Ramírez'
        if es_extra else
        'Recordatorio de chequeo anual — Dra. Shirley Ramírez'
    )
    ok = send_email_api(
        to_email=email,
        subject=subject,
        html_content=html,
        reply_to=EMAIL_FROM,
    )
    if ok:
        conn = get_db_connection()
        conn.execute('''
            UPDATE patient_followup_prefs
            SET last_annual_sent_at = CURRENT_TIMESTAMP,
                annual_cycle_sent_count = %s,
                updated_at = CURRENT_TIMESTAMP
            WHERE email = %s
        ''', (next_count, email))
        conn.commit()
        conn.close()
    return ok

_prueba_email_lock = Lock()
_prueba_email_last = {}  # email -> timestamp

def enviar_correos_prueba(to_email):
    """Enviar UNA muestra del aviso a la doctora (con Confirmar/Cancelar). Máx. 1 cada 15 min."""
    to_email = (to_email or '').strip().lower()
    if not to_email or not validate_email(to_email):
        return {'ok': False, 'error': 'Email inválido', 'results': []}
    if not EMAIL_CONFIGURED:
        return {'ok': False, 'error': 'Email no configurado', 'results': []}

    now = time.time()
    with _prueba_email_lock:
        last = _prueba_email_last.get(to_email, 0)
        if now - last < 15 * 60:
            mins = int((15 * 60 - (now - last)) / 60) + 1
            return {
                'ok': False,
                'error': f'Espera {mins} min para otra prueba al mismo correo (evita spam).',
                'results': [],
            }
        _prueba_email_last[to_email] = now

    base = _canonical_base_url()
    results = []

    # Una sola cita real pendiente para probar Confirmar/Cancelar
    conn = get_db_connection()
    conn.execute('''
        INSERT INTO appointments
        (first_name, last_name, email, phone, appointment_date, appointment_time,
         appointment_type, medical_insurance, emergency_datetime, reason, status)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    ''', (
        'Paula', 'Prueba', to_email, '8297405073',
        '2026-10-15', '10:00', 'consulta', 'Particular', None,
        'Cita de prueba del sistema (enlace confirmar)', 'pending'
    ))
    prueba_cita_id = conn.lastrowid
    conn.commit()
    conn.close()

    with app.app_context():
        confirm_url = f"{base}{url_for('cita_accion_email', token=_cita_accion_token(prueba_cita_id, 'confirmed'))}"
        cancel_url = f"{base}{url_for('cita_accion_email', token=_cita_accion_token(prueba_cita_id, 'cancelled'))}"

    html = template_cita(
        'Paula', 'Prueba', to_email, '8297405073',
        '15/10/2026', '10:00 a.m.', 'Consulta', 'Particular', '',
        'Cita de prueba del sistema',
        confirm_url=confirm_url,
        cancel_url=cancel_url,
    )
    ok = send_email_api(
        to_email=to_email,
        subject='[PRUEBA] Nueva solicitud de cita — Paula Prueba',
        html_content=html,
        reply_to=EMAIL_FROM,
    )
    results.append({'label': 'aviso_doctora', 'ok': ok})
    return {'ok': ok, 'error': None if ok else 'No se pudo enviar', 'results': results}

def procesar_recordatorios_anuales(dry_run=True):
    """Lista o envía recordatorios anuales. dry_run=True no envía."""
    candidatas = listar_candidatas_recordatorio_anual()
    enviados = []
    fallidos = []
    if dry_run:
        return {'dry_run': True, 'candidatas': candidatas, 'enviados': [], 'fallidos': []}
    for p in candidatas:
        try:
            if enviar_recordatorio_anual(p):
                enviados.append(p['email'])
            else:
                fallidos.append(p['email'])
        except Exception as e:
            print(f"❌ Recordatorio anual falló para {p.get('email')}: {e}")
            fallidos.append(p.get('email'))
    return {
        'dry_run': False,
        'candidatas': candidatas,
        'enviados': enviados,
        'fallidos': fallidos,
    }

def listar_citas_recordatorio_24h(hoy=None):
    """Citas confirmadas para mañana (zona RD) con email, sin recordatorio previo."""
    from datetime import timedelta
    hoy = hoy or obtener_fecha_rd()
    manana = hoy + timedelta(days=1)
    manana_s = manana.strftime('%Y-%m-%d')
    _ensure_appointment_email_log()
    conn = get_db_connection()
    rows = conn.execute('''
        SELECT id, first_name, last_name, email, phone,
               appointment_date, appointment_time, appointment_type, emergency_datetime, reason
        FROM appointments
        WHERE status = 'confirmed'
          AND email IS NOT NULL AND email != ''
          AND (
            appointment_date = %s
            OR LEFT(COALESCE(emergency_datetime, ''), 10) = %s
          )
        ORDER BY appointment_time ASC, id ASC
        LIMIT %s
    ''', (manana_s, manana_s, PRE_APPOINTMENT_REMINDER_BATCH_LIMIT)).fetchall()
    conn.close()

    candidatas = []
    for row in rows:
        email = (row.get('email') or '').strip().lower()
        if not email or not validate_email(email):
            continue
        appt_id = row.get('id')
        if _ya_se_envio_email_cita(appt_id, email, PRE_APPOINTMENT_REMINDER_STATUS, horas=72):
            continue
        fecha_raw = row.get('appointment_date') or row.get('emergency_datetime')
        fecha_fmt, hora_fmt = _formato_fecha_hora_cita(fecha_raw, row.get('appointment_time'))
        if not fecha_fmt and row.get('emergency_datetime'):
            fecha_fmt, hora_fmt = _formato_fecha_hora_cita(
                row.get('emergency_datetime'), row.get('emergency_datetime')
            )
        candidatas.append({
            'id': appt_id,
            'email': email,
            'first_name': row.get('first_name') or '',
            'last_name': row.get('last_name') or '',
            'fecha': fecha_fmt or manana.strftime('%d/%m/%Y'),
            'hora': hora_fmt or '',
            'tipo': row.get('appointment_type') or 'consulta',
            'fecha_cita': manana,
            'idioma': _idioma_y_motivo_paciente(row.get('reason'))[0],
        })
    return candidatas

def enviar_recordatorio_cita_24h(cita):
    """Enviar recordatorio de cita para mañana (en el idioma de la paciente) y registrar en log."""
    email = cita['email']
    idioma = cita.get('idioma') or 'es'
    nombre = (cita.get('first_name') or '').strip() or ('hola' if idioma == 'es' else '')
    apellido = (cita.get('last_name') or '').strip()
    fecha, hora = _fecha_hora_correo(cita.get('fecha'), cita.get('hora'), idioma)
    html = template_recordatorio_cita_24h(
        nombre, apellido, fecha, hora, cita.get('tipo'),
        maps_url=SITE_MAPS_URL, idioma=idioma,
    )
    asuntos = ASUNTOS_CITA_PACIENTE.get(idioma) or ASUNTOS_CITA_PACIENTE['es']
    ok = send_email_api(
        to_email=email,
        subject=asuntos.get('manana') or 'Recordatorio: tu cita es mañana — Dra. Shirley Ramírez',
        html_content=html,
        reply_to=EMAIL_FROM,
    )
    if ok:
        _registrar_email_cita_enviado(cita.get('id'), email, PRE_APPOINTMENT_REMINDER_STATUS)
        print(f"✅ Recordatorio 24h enviado a {email} (cita {cita.get('id')})")
    return ok

def procesar_recordatorios_cita_24h(dry_run=True):
    """Lista o envía recordatorios de citas confirmadas para mañana."""
    candidatas = listar_citas_recordatorio_24h()
    enviados = []
    fallidos = []
    if dry_run:
        return {'dry_run': True, 'candidatas': candidatas, 'enviados': [], 'fallidos': []}
    for c in candidatas:
        try:
            if enviar_recordatorio_cita_24h(c):
                enviados.append(c['email'])
            else:
                fallidos.append(c['email'])
        except Exception as e:
            print(f"❌ Recordatorio 24h falló para {c.get('email')}: {e}")
            fallidos.append(c.get('email'))
    return {
        'dry_run': False,
        'candidatas': candidatas,
        'enviados': enviados,
        'fallidos': fallidos,
    }

def send_email(destinatario, asunto, cuerpo):
    """Función genérica para enviar emails HTML (wrapper de send_email_api)."""
    try:
        if not EMAIL_CONFIGURED:
            print("\n⚠️ CONFIGURACIÓN DE EMAIL PENDIENTE")
            print("Por favor, configura RESEND_API_KEY o SENDGRID_API_KEY")
            return False
        
        # Verificar que el destinatario tenga email
        if not destinatario:
            print("\n⚠️ No se proporcionó un destinatario")
            return False
        
        print("\n" + "=" * 60)
        print("📧 ENVIANDO EMAIL")
        print("=" * 60)
        print(f"📧 Destinatario: {destinatario}")
        print(f"📝 Asunto: {asunto}")
        
        success = send_email_api(
            to_email=destinatario,
            subject=asunto,
            html_content=cuerpo
        )
        
        if success:
            print("\n✅ EMAIL ENVIADO EXITOSAMENTE")
            print("=" * 60 + "\n")
        
        return success
        
    except Exception as e:
        print("\n" + "=" * 60)
        print("❌ ERROR AL ENVIAR EMAIL")
        print("=" * 60)
        print(f"Error: {e}")
        print("=" * 60 + "\n")
        return False

@app.route('/contacto', methods=['GET', 'POST'])
def contact():
    """Página de contacto"""
    if request.method == 'POST':
        try:
            # Rate limit solo para POST (envío de formularios)
            client_ip = request.remote_addr
            current_time = time.time()
            
            with rate_limit_lock:
                # Limpiar requests antiguos (últimos 5 minutos)
                request_counts[f'{client_ip}_contact'] = [
                    req_time for req_time in request_counts.get(f'{client_ip}_contact', [])
                    if current_time - req_time < 300  # 5 minutos
                ]
                
                # Verificar límite (5 envíos por 5 minutos)
                if len(request_counts.get(f'{client_ip}_contact', [])) >= 5:
                    flash('⚠️ Has enviado demasiados mensajes. Por favor espera 5 minutos.', 'warning')
                    return redirect(url_for('contact'))
                
                # Agregar request actual
                if f'{client_ip}_contact' not in request_counts:
                    request_counts[f'{client_ip}_contact'] = []
                request_counts[f'{client_ip}_contact'].append(current_time)
            
            name = request.form.get('name', '')
            email = request.form.get('email', '').strip().lower()  # Normalizar email
            phone_raw = request.form.get('phone', '')
            subject = request.form['subject']
            message = request.form['message']

            name = validar_nombre_contacto(name)
            if not name:
                flash('El nombre solo puede contener letras y espacios (máximo 60 caracteres).', 'warning')
                return redirect(url_for('contact'))

            phone = validar_telefono_contacto(phone_raw)
            if not phone:
                flash('El teléfono debe tener exactamente 10 dígitos numéricos.', 'warning')
                return redirect(url_for('contact'))
            
            # Validar Google reCAPTCHA
            recaptcha_response = request.form.get('g-recaptcha-response')
            print(f"🔐 reCAPTCHA Token recibido: {recaptcha_response[:50] if recaptcha_response else 'NINGUNO'}")
            print(f"🔑 RECAPTCHA_SITE_KEY configurada: {'Sí' if RECAPTCHA_SITE_KEY else 'No'}")
            print(f"🔑 RECAPTCHA_SECRET_KEY configurada: {'Sí' if RECAPTCHA_SECRET_KEY else 'No'}")
            
            # Solo validar reCAPTCHA si está configurada
            if RECAPTCHA_SITE_KEY and RECAPTCHA_SECRET_KEY:
                if not verificar_recaptcha(recaptcha_response):
                    flash('⚠️ Por favor, completa la verificación de seguridad (reCAPTCHA).', 'warning')
                    return redirect(url_for('contact'))
            else:
                print("⚠️ reCAPTCHA no configurada, saltando validación")
            
            # Validar que todos los campos estén completos
            if not all([name, email, phone, subject, message]):
                flash('Por favor, completa todos los campos obligatorios.', 'danger')
                return redirect(url_for('contact'))
            
            # Verificar si el email está en la lista negra (SILENCIOSAMENTE)
            conn = get_db_connection()
            blacklist_check = conn.execute(
                'SELECT id FROM email_blacklist WHERE email = %s', 
                (email,)
            ).fetchone()
            
            if blacklist_check:
                # Email bloqueado - mostrar mensaje de éxito pero NO guardar ni enviar
                conn.close()
                print(f"🚫 Email bloqueado rechazado silenciosamente: {email}")
                flash('¡Mensaje enviado correctamente! Te contactaremos pronto.', 'success')
                return redirect(url_for('contact'))
            
            # Email válido - procesar normalmente
            # Guardar en base de datos
            conn.execute('''
                INSERT INTO contact_messages (name, email, phone, subject, message)
                VALUES (%s, %s, %s, %s, %s)
            ''', (name, email, phone, subject, message))
            conn.commit()
            conn.close()
            
            # Enviar email de notificación (síncrono para no perderlo en Railway)
            email_ok = enviar_email_notificacion(name, email, phone, subject, message)
            if not email_ok:
                print(f"⚠️ Mensaje guardado (ID contacto) pero email NO enviado a {EMAIL_DESTINATARIO}")
            
            flash('¡Mensaje enviado correctamente! Te contactaremos pronto.', 'success')
            return redirect(url_for('contact'))
            
        except Exception as e:
            # Capturar cualquier error y mostrar un mensaje amigable al usuario
            print(f"❌ ERROR EN CONTACTO: {e}")
            import traceback
            traceback.print_exc()
            flash('⚠️ Ocurrió un error al enviar tu mensaje. Por favor intenta nuevamente.', 'danger')
            return redirect(url_for('contact'))
    
    return render_template('contact.html')

@app.route('/api/horarios-disponibles', methods=['GET'])
def horarios_disponibles():
    """API para obtener horarios disponibles según la fecha (obedece horario semanal admin)."""
    fecha = request.args.get('fecha')
    
    if not fecha:
        return jsonify({'error': 'Fecha requerida'}), 400
    
    try:
        from datetime import datetime, timedelta, time as time_cls
        fecha_obj = datetime.strptime(fecha, '%Y-%m-%d')
        dia_semana = fecha_obj.weekday()  # 0=Lunes … 6=Domingo

        if fecha_bloqueada(fecha_obj.date()):
            return jsonify({'horarios': [], 'rango': None, 'bloqueado': True,
                            'dia': _t(DIAS_SEMANA_ES.get(dia_semana) or '')})

        cfg = horario_del_dia(dia_semana)
        if not cfg or not cfg.get('enabled'):
            return jsonify({'horarios': [], 'rango': None, 'dia': _t(DIAS_SEMANA_ES.get(dia_semana) or '')})

        horarios_base = generar_slots_horario(
            cfg['start_time'], cfg['end_time'], cfg.get('slot_minutes') or 30
        )
        if not horarios_base:
            return jsonify({
                'horarios': [],
                'rango': f"{cfg['start_time']}–{cfg['end_time']}",
                'dia': _t(cfg['nombre']),
            })
        
        def _norm_hora(val):
            """Normaliza TIME/str a HH:MM para comparar con horarios_base."""
            if val is None:
                return None
            if isinstance(val, timedelta):
                total = int(val.total_seconds())
                if total < 0:
                    return None
                hh, rem = divmod(total, 3600)
                mm = (rem // 60)
                return f"{hh:02d}:{mm:02d}"
            if isinstance(val, time_cls):
                return val.strftime('%H:%M')
            if isinstance(val, datetime):
                return val.strftime('%H:%M')
            s = str(val).strip()
            if not s:
                return None
            for fmt in ('%H:%M:%S', '%H:%M', '%I:%M %p', '%I:%M:%S %p'):
                try:
                    return datetime.strptime(s, fmt).strftime('%H:%M')
                except ValueError:
                    continue
            if len(s) >= 5 and s[2] == ':':
                return s[:5]
            return s

        exclude_raw = request.args.get('exclude_appointment_id')
        exclude_id = None
        if exclude_raw and str(exclude_raw).strip().isdigit():
            exclude_id = int(str(exclude_raw).strip())

        conn = get_db_connection()
        if exclude_id:
            citas_ocupadas = conn.execute(
                '''SELECT appointment_time FROM appointments
                   WHERE appointment_date = %s AND status != %s AND id != %s''',
                (fecha, 'cancelled', exclude_id),
            ).fetchall()
        else:
            citas_ocupadas = conn.execute(
                'SELECT appointment_time FROM appointments WHERE appointment_date = %s AND status != %s',
                (fecha, 'cancelled'),
            ).fetchall()
        conn.close()
        
        horarios_ocupados = set()
        for cita in citas_ocupadas or []:
            raw = cita.get('appointment_time') if isinstance(cita, dict) else (cita[0] if cita else None)
            hora_n = _norm_hora(raw)
            if hora_n:
                horarios_ocupados.add(hora_n)
        
        horarios_libres = [h for h in horarios_base if h not in horarios_ocupados]
        
        return jsonify({
            'horarios': horarios_libres,
            'rango': f"{cfg['start_time']}–{cfg['end_time']}",
            'dia': _t(cfg['nombre']),
            'slot_minutes': cfg.get('slot_minutes') or 30,
        })
        
    except Exception as e:
        print(f"❌ Error horarios_disponibles({fecha}): {e}")
        return jsonify({'error': str(e)}), 500

# ===================== Chat con IA (Sofía) =====================
import chatbot_sofia
if chatbot_sofia.anthropic is None:
    print("⚠️ Sofía apagada: no está instalada la librería 'anthropic' (revisa requirements.txt / build).")
elif not os.getenv('ANTHROPIC_API_KEY'):
    print("⚠️ Sofía apagada: falta la variable ANTHROPIC_API_KEY en el entorno.")
else:
    print(f"✅ Sofía activa con el modelo {chatbot_sofia.MODEL}")


def _ahora_rd():
    from datetime import timezone
    return datetime.now(timezone(timedelta(hours=-4))).replace(tzinfo=None)


def _sofia_consultar_horarios(desde, dias_habiles=3):
    """Horas libres de los próximos días habilitados (máx. 3 días) desde 'desde'."""
    from datetime import date
    hoy = obtener_fecha_rd()
    try:
        inicio = max(date.fromisoformat(str(desde)[:10]), hoy)
    except Exception:
        inicio = hoy
    max_cita = fecha_maxima_cita_rd(hoy)
    ahora_hm = _ahora_rd().strftime('%H:%M')
    resultado = []
    d = inicio
    bloqueadas = fechas_bloqueadas(inicio, max_cita)
    conn = get_db_connection()
    try:
        while d <= max_cita and len(resultado) < dias_habiles:
            cfg = horario_del_dia(d.weekday())
            if cfg and cfg.get('enabled') and d not in bloqueadas:
                slots = generar_slots_horario(cfg['start_time'], cfg['end_time'], cfg.get('slot_minutes') or 30)
                ocupadas = conn.execute(
                    'SELECT appointment_time FROM appointments WHERE appointment_date = %s AND status != %s',
                    (d.isoformat(), 'cancelled'),
                ).fetchall() or []
                tomadas = set()
                for r in ocupadas:
                    raw = r.get('appointment_time') if isinstance(r, dict) else r[0]
                    if isinstance(raw, timedelta):
                        s = int(raw.total_seconds())
                        tomadas.add(f'{s // 3600:02d}:{(s % 3600) // 60:02d}')
                    elif raw is not None:
                        tomadas.add(str(raw)[:5])
                libres = [h for h in slots if h not in tomadas and (d != hoy or h > ahora_hm)]
                if libres:
                    resultado.append({
                        'fecha': d.isoformat(),
                        'dia': cfg.get('nombre') or DIAS_SEMANA_ES.get(d.weekday()),
                        'horas_libres': [{'hora': h, 'texto': chatbot_sofia.hora_12(h)} for h in libres],
                    })
            d += timedelta(days=1)
    finally:
        conn.close()
    if not resultado:
        return {'dias': [], 'nota': f'No hay horas libres hasta el {max_cita.isoformat()}. Ofrece el WhatsApp del consultorio.'}
    return {'dias': resultado, 'fecha_maxima': max_cita.isoformat()}


_SOFIA_ESTADOS_CITA = {'pending': 'pendiente de confirmar', 'confirmed': 'confirmada',
                       'completed': 'completada', 'cancelled': 'cancelada'}


def _sofia_consultar_cita(args, client_ip):
    """Citas próximas (desde ayer) pedidas con ese teléfono, para que Sofía diga si existen.
    Solo devuelve nombre de pila, día, hora y estado; nunca correo, apellido ni motivo.
    Máx. 5 búsquedas por hora y por IP, para que nadie recorra números ajenos."""
    clave = f'{client_ip}_chat_consulta_cita'
    ahora = time.time()
    with rate_limit_lock:
        request_counts[clave] = [t for t in request_counts[clave] if ahora - t < 3600]
        if len(request_counts[clave]) >= 5:
            return {'citas': [], 'error': 'Se alcanzó el límite de consultas por chat. Ofrece el WhatsApp del consultorio.'}
        request_counts[clave].append(ahora)

    digitos = ''.join(c for c in str(args.get('telefono') or '') if c.isdigit())
    if digitos.startswith('1') and len(digitos) == 11:
        digitos = digitos[1:]
    if len(digitos) != 10:
        return {'citas': [], 'error': 'El teléfono debe tener 10 dígitos (por ejemplo 809-555-1234). Pídele que lo revise.'}

    desde = (obtener_fecha_rd() - timedelta(days=1)).isoformat()
    conn = get_db_connection()
    try:
        filas = conn.execute(
            "SELECT first_name, phone, appointment_date, appointment_time, status FROM appointments "
            "WHERE appointment_date >= %s AND REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(phone, '-', ''), ' ', ''), "
            "'(', ''), ')', ''), '+', '') LIKE %s ORDER BY appointment_date, appointment_time LIMIT 10",
            (desde, '%' + digitos)).fetchall() or []
    finally:
        conn.close()

    citas = []
    for r in filas:
        tel = ''.join(c for c in str(r.get('phone') or '') if c.isdigit())
        if tel[-10:] != digitos:        # el LIKE es amplio: aquí se exige el número exacto
            continue
        hhmm = r.get('appointment_time')
        if isinstance(hhmm, timedelta):
            seg = int(hhmm.total_seconds())
            hhmm = f'{seg // 3600:02d}:{(seg % 3600) // 60:02d}'
        hhmm = str(hhmm or '')[:5]
        fecha = r.get('appointment_date')
        fecha_iso = fecha.isoformat() if hasattr(fecha, 'isoformat') else str(fecha or '')[:10]
        try:
            from datetime import date as _date
            dia_txt = _fecha_larga_es(_date.fromisoformat(fecha_iso))
        except Exception:
            dia_txt = fecha_iso
        estado = (r.get('status') or 'pending').strip().lower()
        citas.append({
            'nombre': (r.get('first_name') or '').strip().split(' ')[0],
            'fecha': fecha_iso,
            'dia_texto': dia_txt,
            'hora_texto': chatbot_sofia.hora_12(hhmm) if hhmm else '',
            'estado': _SOFIA_ESTADOS_CITA.get(estado, estado),
        })
        if len(citas) >= 3:
            break
    if not citas:
        return {'citas': [], 'nota': 'No hay citas próximas con ese número.'}
    return {'citas': citas}


def _sofia_registrar_cita(args, client_ip):
    """Guardar la cita pedida por chat (mismas validaciones y correos que el formulario)."""
    clave = f'{client_ip}_chat_booking'
    ahora = time.time()
    with rate_limit_lock:
        request_counts[clave] = [t for t in request_counts[clave] if ahora - t < 3600]
        if len(request_counts[clave]) >= 2:
            return {'ok': False, 'error': 'Se alcanzó el límite de citas por chat. Ofrece el WhatsApp del consultorio.'}

    first_name = sanitize_input(args.get('nombre', ''))[:50]
    last_name = sanitize_input(args.get('apellido', ''))[:50]
    email = sanitize_input(args.get('email', '')).strip().lower()
    phone = sanitize_input(args.get('telefono', ''))
    if not first_name or not last_name:
        return {'ok': False, 'error': 'Falta nombre o apellido.'}
    if re.search(r'\d', f'{first_name} {last_name}'):
        return {'ok': False, 'error': 'El nombre no puede contener números.'}
    # El correo es opcional: si la paciente no lo da, la cita se guarda igual y el
    # consultorio la confirma por teléfono o WhatsApp.
    if email in ('no', 'ninguno', 'n/a', 'na', '-'):
        email = ''
    if email and not validate_email(email):
        return {'ok': False, 'error': 'El correo no es válido. Pídele que lo revise o sigue sin correo si prefiere.'}
    if not validate_phone(phone):
        return {'ok': False, 'error': 'El teléfono no es válido (mínimo 10 dígitos).'}

    fecha_pedida = str(args.get('fecha') or '').strip()[:10]
    hora_pedida = str(args.get('hora') or '').strip()[:5]
    seguro = 'Con seguro' if args.get('con_seguro') else 'Privado'
    motivo = MOTIVO_CITA_CHAT
    # Si la conversación fue en inglés o kreyòl: aviso para la doctora y correos en ese idioma
    nota_idioma = NOTAS_IDIOMA_CITA.get(str(args.get('idioma') or '').strip().lower())
    if nota_idioma:
        motivo = f'{nota_idioma} {motivo}'

    # 1) ¿Es la MISMA cita ya registrada (el modelo repitió la herramienta)? Antes de validar,
    #    porque la validación la vería como "horario ocupado" por la propia paciente.
    #    Se reconoce por el correo o, si no dio correo, por el teléfono.
    conn = get_db_connection()
    try:
        if email:
            previa = conn.execute('''
                SELECT id FROM appointments
                WHERE LOWER(email) = %s AND appointment_date = %s AND LEFT(appointment_time, 5) = %s
                  AND status != %s
                ORDER BY id DESC LIMIT 1''', (email, fecha_pedida, hora_pedida, 'cancelled')).fetchone()
        else:
            previa = conn.execute('''
                SELECT id FROM appointments
                WHERE phone = %s AND appointment_date = %s AND LEFT(appointment_time, 5) = %s
                  AND status != %s AND reason = %s
                ORDER BY id DESC LIMIT 1''', (phone, fecha_pedida, hora_pedida, 'cancelled', motivo)).fetchone()
    finally:
        conn.close()
    if previa:
        previa_id = previa['id'] if isinstance(previa, dict) else previa[0]
        print(f"ℹ️ Cita por chat ya existía ({previa_id}); no se duplica")
        return {'ok': True, 'fecha': fecha_pedida, 'hora': hora_pedida, 'nombre': first_name, 'email': email,
                'ya_existia': True,
                'correo_enviado': bool(email) and _ya_se_envio_email_cita(previa_id, email, 'pending', horas=72)}

    # 2) Día habilitado, hora del horario y no ocupada (mismas reglas que el panel)
    ok, res = _validar_fecha_hora_cita_admin(fecha_pedida, hora_pedida)
    if not ok:
        return {'ok': False, 'error': res}
    fecha, hora = res['fecha'], res['hora_display']
    # 3) Si es para hoy, que la hora no haya pasado mientras la paciente daba sus datos
    ahora_rd = _ahora_rd()
    if fecha == ahora_rd.date().isoformat() and hora <= ahora_rd.strftime('%H:%M'):
        return {'ok': False, 'error': 'Esa hora de hoy ya pasó. Ofrece al paciente las siguientes horas libres.'}
    base_resp = {'ok': True, 'fecha': fecha, 'hora': hora, 'nombre': first_name, 'email': email}

    conn = get_db_connection()
    try:
        conn.execute('''
            INSERT INTO appointments (first_name, last_name, email, phone, appointment_date, appointment_time, appointment_type, medical_insurance, emergency_datetime, reason)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ''', (first_name, last_name, email, phone, fecha, hora, None, seguro, None, motivo))
        appointment_id = conn.lastrowid
        conn.commit()
    finally:
        conn.close()
    with rate_limit_lock:
        request_counts[clave].append(ahora)
    print(f"✅ Cita por chat {appointment_id} guardada: {fecha} {hora}")

    # 1) Correo a la paciente (el que más importa). Su resultado real se le dice en el chat.
    correo_paciente = False
    if email:
        try:
            correo_paciente = bool(enviar_email_confirmacion_cita(
                email, first_name, last_name, fecha, hora, 'Consulta', 'pending', motivo,
                appointment_id=appointment_id, force=True))  # cita recién creada: nunca es duplicado
        except Exception as e:
            print(f"❌ Cita por chat {appointment_id}: error enviando correo a la paciente: {e}")
        if not correo_paciente:
            print(f"❌ Cita por chat {appointment_id}: la paciente NO recibió el correo de confirmación")
    else:
        print(f"ℹ️ Cita por chat {appointment_id}: la paciente no dio correo (se confirma por teléfono)")

    # 2) Aviso a la doctora; si la paciente no recibió correo, se lo decimos para que la llame.
    if correo_paciente:
        motivo_doctora = motivo
    elif not email:
        motivo_doctora = (f"{motivo}. La paciente no dio correo: confírmale la cita por teléfono o WhatsApp.")
    else:
        motivo_doctora = (f"{motivo}. ATENCIÓN: no se pudo enviar el correo de confirmación a la paciente; "
                          "contáctala por teléfono o WhatsApp.")
    try:
        enviar_email_cita(first_name, last_name, email, phone, fecha, hora, None, seguro, None, motivo_doctora,
                          appointment_id=appointment_id)
    except Exception as e:
        print(f"❌ Cita por chat {appointment_id}: error avisando a la doctora: {e}")
    return dict(base_resp, correo_enviado=correo_paciente)


def _sofia_recordatorio_anual(args):
    """Activar el recordatorio anual (mismo opt-in del formulario) para una cita recién hecha por chat."""
    email = sanitize_input(args.get('email', '')).strip().lower()
    if not email or not validate_email(email):
        return {'ok': False, 'error': 'Correo no válido.'}
    conn = get_db_connection()
    try:
        cita = conn.execute(
            '''SELECT first_name, last_name, phone, appointment_date, appointment_time FROM appointments
               WHERE LOWER(email) = %s AND reason LIKE %s AND status != %s
                 AND created_at >= NOW() - INTERVAL 3 HOUR
               ORDER BY id DESC LIMIT 1''',
            (email, '%' + MOTIVO_CITA_CHAT, 'cancelled'),  # puede llevar delante la nota de idioma
        ).fetchone()
    finally:
        conn.close()
    if not cita:
        # Sin cita reciente por chat con ese correo: no inscribir correos ajenos
        print(f"⚠️ Recordatorio anual por chat: no hay cita reciente con ese correo")
        return {'ok': False, 'error': 'Solo se puede activar con el correo de la cita que acabas de registrar.'}
    ok = upsert_annual_reminder_opt_in(email, cita.get('first_name'), cita.get('last_name'), cita.get('phone'))
    _, hora = _formato_fecha_hora_cita(cita.get('appointment_date'), cita.get('appointment_time'))
    datos = {'email': email, 'nombre': cita.get('first_name') or '',
             # mensaje_recordatorio espera AAAA-MM-DD y HH:MM
             'fecha': str(cita.get('appointment_date') or '')[:10], 'hora': hora or ''}
    if ok:
        print(f"✅ Recordatorio anual activado por chat")
        return dict(datos, ok=True)
    print(f"❌ Recordatorio anual por chat: no se pudo guardar")
    return dict(datos, ok=False, error='No se pudo guardar.')


def _sofia_horario_semanal():
    """Texto del horario semanal configurado en el panel (appointment_weekly_schedule)."""
    lineas = []
    for dia in range(7):
        cfg = horario_del_dia(dia)
        nombre = (cfg or {}).get('nombre') or DIAS_SEMANA_ES.get(dia)
        if cfg and cfg.get('enabled'):
            lineas.append(f"- {nombre}: de {chatbot_sofia.hora_12(cfg['start_time'])} "
                          f"a {chatbot_sofia.hora_12(cfg['end_time'])}")
        else:
            lineas.append(f"- {nombre}: no hay consulta")
    try:
        hoy = obtener_fecha_rd()
        dias = sorted(fechas_bloqueadas(hoy, fecha_maxima_cita_rd(hoy)))
    except Exception:
        dias = []
    if dias:
        lineas.append('Fechas concretas en que la doctora NO atiende (no ofrezcas ni agendes esos días; '
                      'si preguntan por qué, solo di que ese día no hay consulta): '
                      + ', '.join(_fecha_larga_es(d) for d in dias[:20]))
    return '\n'.join(lineas)


# Aviso de horario y días sin consulta (saludo de Sofía y formulario). Caché corta: cambia poco y
# se muestra en todas las páginas; al guardar el horario o un bloqueo se vacía en este proceso.
_AVISO_AGENDA_CACHE = {}
_AVISO_AGENDA_TTL = 120
AVISO_BLOQUEOS_DIAS = 30   # solo se avisan los días sin consulta de las próximas semanas


def _vaciar_aviso_agenda():
    _AVISO_AGENDA_CACHE.clear()
    _PROXIMO_TURNO_CACHE.update(t=0.0, v=None)


def _aviso_agenda(idioma='es', con_horario=True):
    """'📅 Atendemos con cita los martes de … Del lunes 21 al viernes 25 de diciembre no hay consulta.'"""
    clave = (idioma, con_horario)
    ahora = time.time()
    c = _AVISO_AGENDA_CACHE.get(clave)
    if c and ahora - c[0] < _AVISO_AGENDA_TTL:
        return c[1]
    try:
        hoy = obtener_fecha_rd()
        hasta = min(hoy + timedelta(days=AVISO_BLOQUEOS_DIAS), fecha_maxima_cita_rd(hoy))
        horario = ([(r['day_of_week'], r['start_time'], r['end_time'])
                    for r in obtener_horario_semanal_citas() if r['enabled']] if con_horario else [])
        bloqueos = [(max(b['inicio'], hoy), min(b['fin'], hasta)) for b in obtener_bloqueos(hoy, hasta)]
        texto = chatbot_sofia.aviso_agenda(horario, bloqueos, idioma)
    except Exception as e:
        print(f"⚠️ Aviso de agenda: {e}")
        texto = ''
    _AVISO_AGENDA_CACHE[clave] = (ahora, texto)
    return texto


@app.context_processor
def inject_aviso_agenda():
    # Funciones (no valores): solo consultan la BD si la plantilla las usa
    ui = _idioma_interfaz()
    return {'sofia_aviso_agenda': lambda: _aviso_agenda(ui),
            'aviso_dias_sin_consulta': lambda: _aviso_agenda(ui, con_horario=False)}


_PROXIMO_TURNO_CACHE = {'t': 0.0, 'v': None}


def _sofia_proximo_turno():
    """{'fecha', 'hora'} del primer turno libre; {} si no hay ninguno; None si no se pudo consultar."""
    ahora = time.time()
    if _PROXIMO_TURNO_CACHE['v'] is not None and ahora - _PROXIMO_TURNO_CACHE['t'] < 60:
        return _PROXIMO_TURNO_CACHE['v']
    try:
        r = _sofia_consultar_horarios(obtener_fecha_rd().isoformat(), dias_habiles=1)
        d = (r.get('dias') or [None])[0]
        valor = ({'fecha': d['fecha'], 'hora': d['horas_libres'][0]['hora']}
                 if d and d.get('horas_libres') else {})
    except Exception as e:
        print(f"⚠️ Sofía: no se pudo consultar el próximo turno: {e}")
        return None
    _PROXIMO_TURNO_CACHE.update(t=ahora, v=valor)
    return valor


_SOFIA_ARTICULOS_CACHE = {'t': 0.0, 'v': []}


def _sofia_articulos():
    """Artículos publicados (solo los aprobados) para que Sofía los recomiende. Cacheado 5 min."""
    import time
    ahora = time.time()
    if ahora - _SOFIA_ARTICULOS_CACHE['t'] < 300:
        return _SOFIA_ARTICULOS_CACHE['v']
    valor = _SOFIA_ARTICULOS_CACHE['v']
    try:
        base = _canonical_base_url()
        valor = [{'titulo': a['titulo'], 'resumen': a.get('meta_descripcion') or '',
                  'url': f"{base}{url_for('articulo_detalle', slug=a['slug'])}"}
                 for a in _articulos_publicados() if a.get('titulo') and a.get('slug')]
    except Exception as e:
        print(f"⚠️ Sofía: no se pudieron leer los artículos: {e}")
    _SOFIA_ARTICULOS_CACHE.update(t=ahora, v=valor)
    return valor


@app.route('/api/chat', methods=['POST'])
@rate_limit(max_requests=15, window=60)
def api_chat():
    """Chat con Sofía. Si la IA no está disponible responde 503 y el navegador usa el bot de respuestas fijas."""
    if not chatbot_sofia.disponible():
        return jsonify({'error': 'ia_no_disponible'}), 503
    data = request.get_json(silent=True) or {}
    historial = chatbot_sofia.limpiar_historial(data.get('messages'))
    if not historial:
        return jsonify({'error': 'mensaje_vacio'}), 400
    client_ip = request.headers.get('X-Forwarded-For', request.remote_addr or '').split(',')[0].strip()
    # Idioma de la página del chat; si es una página vieja que no lo manda, se deduce de la dirección
    idioma_pagina = str(data.get('idioma') or '')
    if idioma_pagina not in ('es', 'en', 'ht'):
        ruta = str(data.get('pagina') or '')
        idioma_pagina = 'en' if ruta.startswith('/en') else ('ht' if ruta.startswith('/ht') else 'es')
    try:
        texto, cita_ok, botones = chatbot_sofia.responder(
            historial,
            ahora_rd=_ahora_rd(),
            direccion=SITE_ADDRESS,
            whatsapp=SITE_PHONE_DISPLAY,
            horario_semanal=_sofia_horario_semanal(),
            maps_url=SITE_MAPS_URL,
            consultar_horarios=_sofia_consultar_horarios,
            registrar_cita=lambda a: _sofia_registrar_cita(a, client_ip),
            recordatorio_anual=_sofia_recordatorio_anual,
            articulos=_sofia_articulos(),
            consultar_cita=lambda a: _sofia_consultar_cita(a, client_ip),
            idioma_pagina=idioma_pagina,
            proximo_turno=_sofia_proximo_turno(),
        )
    except Exception as e:
        print(f"❌ ERROR /api/chat: {type(e).__name__}: {e}")
        return jsonify({'error': 'ia_error'}), 503
    if not texto:
        botones = []
        idioma = chatbot_sofia.idioma_esperado(historial, idioma_pagina)
        if idioma == 'en':
            texto = (f"Sorry, I couldn't answer that here. Write to us on WhatsApp at "
                     f"{SITE_PHONE_DISPLAY} and we'll be happy to help.")
        elif idioma == 'ht':
            texto = (f"Eskize m, mwen pa t ka reponn sa a isit la. Ekri nou sou WhatsApp nan "
                     f"{SITE_PHONE_DISPLAY} e n ap ede w ak plezi.")
        else:
            texto = (f'Disculpa, no pude responder eso por aquí. Escríbenos por WhatsApp al '
                     f'{SITE_PHONE_DISPLAY} y con gusto te ayudamos.')
    _sofia_guardar_conversacion(data.get('conv_id'), data.get('pagina'), historial, texto, cita_ok)
    if data.get('formato') != 'negritas':
        # Página vieja (abierta antes de un despliegue): no sabe mostrar **negritas**, se quitan
        texto = texto.replace('**', '')
    return jsonify({'reply': texto, 'appointment_created': cita_ok, 'botones': botones or []})


_RE_CONV_ID = re.compile(r'^[A-Za-z0-9-]{8,40}$')


def _sofia_guardar_conversacion(conv_id, pagina, historial, respuesta, cita_ok):
    """Guarda la conversación SIN correos, teléfonos ni nombres. Nunca rompe el chat si falla."""
    conv_id = str(conv_id or '')
    if not _RE_CONV_ID.match(conv_id):
        return
    try:
        msgs = chatbot_sofia.anonimizar_conversacion(
            [m for m in historial if isinstance(m.get('content'), str)]
            + [{'role': 'assistant', 'content': respuesta}])
        turnos = sum(1 for m in historial if m.get('role') == 'user'
                     and not str(m.get('content', '')).startswith('(El paciente abrió'))
        _preparar_tablas_nuevas()
        conn = get_db_connection()
        try:
            conn.execute('''
                INSERT INTO sofia_conversaciones (conv_id, pagina, mensajes, turnos_paciente, cita_creada)
                VALUES (%s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE mensajes = VALUES(mensajes),
                    turnos_paciente = VALUES(turnos_paciente),
                    cita_creada = GREATEST(cita_creada, VALUES(cita_creada))
            ''', (conv_id, str(pagina or '')[:120], json.dumps(msgs, ensure_ascii=False),
                  turnos, 1 if cita_ok else 0))
            conn.commit()
        finally:
            conn.close()
    except Exception as e:
        print(f"⚠️ No se pudo guardar conversación de Sofía: {e}")


def _appointment_form_draft_from_request():
    """Conservar lo que la paciente escribió si falla la validación."""
    return {
        'full_name': (request.form.get('full_name') or '').strip(),
        'email': (request.form.get('email') or '').strip(),
        'phone': (request.form.get('phone') or '').strip(),
        'service_detail': (request.form.get('service_detail') or '').strip(),
        'appointment_type': (request.form.get('appointment_type') or '').strip(),
        'medical_insurance': (request.form.get('medical_insurance') or '').strip(),
        'appointment_date': (request.form.get('appointment_date') or '').strip(),
        'appointment_time': (request.form.get('appointment_time') or '').strip(),
        'emergency_datetime': (request.form.get('emergency_datetime') or '').strip(),
        'reason': (request.form.get('reason') or '').strip(),
        'annual_reminder_opt_in': request.form.get('annual_reminder_opt_in') in ('1', 'on', 'true', 'yes'),
    }


def _render_request_appointment(form_data=None):
    hoy_rd = obtener_fecha_rd()
    max_cita = fecha_maxima_cita_rd(hoy_rd)
    return render_template(
        'request_appointment.html',
        fecha_hoy_rd=hoy_rd.strftime('%Y-%m-%d'),
        fecha_max_cita=max_cita.strftime('%Y-%m-%d'),
        fecha_max_cita_es=_fecha_corta(max_cita),
        cita_fecha_max_dias=CITA_FECHA_MAX_DIAS,
        dias_habiles_js=dias_habiles_js(),
        fechas_bloqueadas_js=sorted(d.isoformat() for d in fechas_bloqueadas(hoy_rd, max_cita)),
        hint_dias_habiles=texto_hint_dias_habiles(),
        form_data=form_data or {},
    )


def _split_full_name(full_name):
    """Divide nombre completo en nombre/apellido (soporta espacios unicode)."""
    raw = re.sub(r'\s+', ' ', (full_name or '').strip())
    parts = [p for p in raw.split(' ') if p]
    if len(parts) < 2:
        return None, None
    return parts[0], ' '.join(parts[1:])


@app.route('/solicitar-cita', methods=['GET', 'POST'])
def request_appointment():
    """Solicitar cita"""
    if request.method == 'POST':
        draft = _appointment_form_draft_from_request()
        try:
            # Rate limit solo para POST (envío de formularios)
            client_ip = request.remote_addr
            current_time = time.time()
            
            with rate_limit_lock:
                # Limpiar requests antiguos (últimos 5 minutos)
                request_counts[f'{client_ip}_appointment'] = [
                    req_time for req_time in request_counts.get(f'{client_ip}_appointment', [])
                    if current_time - req_time < 300  # 5 minutos
                ]
                
                # Verificar límite (3 envíos por 5 minutos)
                if len(request_counts.get(f'{client_ip}_appointment', [])) >= 3:
                    flash(_t('⚠️ Has enviado demasiadas solicitudes. Por favor espera 5 minutos.'), 'warning')
                    return _render_request_appointment(draft)
                
                # Agregar request actual
                if f'{client_ip}_appointment' not in request_counts:
                    request_counts[f'{client_ip}_appointment'] = []
                request_counts[f'{client_ip}_appointment'].append(current_time)
            
            # Validar y sanitizar entrada
            full_name = sanitize_input(request.form.get('full_name', ''))
            first_name = sanitize_input(request.form.get('first_name', ''))
            last_name = sanitize_input(request.form.get('last_name', ''))
            email = sanitize_input(request.form.get('email', '')).strip().lower()
            phone = sanitize_input(request.form.get('phone', ''))
            appointment_date = sanitize_input(request.form.get('appointment_date', ''))
            appointment_time = sanitize_input(request.form.get('appointment_time', ''))
            # Servicio y seguro ya no se piden en el formulario → NULL en BD
            appointment_type = None
            medical_insurance = None

            # Siempre derivar nombre/apellido desde "Nombre Completo" cuando viene
            if full_name:
                fn, ln = _split_full_name(full_name)
                if not fn or not ln:
                    flash(_t('Por favor, ingresa tu nombre y apellido.'), 'danger')
                    return _render_request_appointment(draft)
                first_name, last_name = fn, ln
            elif not first_name or not last_name:
                flash(_t('Por favor, ingresa tu nombre y apellido.'), 'danger')
                return _render_request_appointment(draft)
            
            # Validar Google reCAPTCHA
            recaptcha_response = request.form.get('g-recaptcha-response')
            print(f"🔐 reCAPTCHA Token recibido (citas): {recaptcha_response[:50] if recaptcha_response else 'NINGUNO'}")
            print(f"🔑 RECAPTCHA_SITE_KEY configurada: {'Sí' if RECAPTCHA_SITE_KEY else 'No'}")
            print(f"🔑 RECAPTCHA_SECRET_KEY configurada: {'Sí' if RECAPTCHA_SECRET_KEY else 'No'}")
            
            # Campo trampa invisible: solo lo rellenan robots. Se finge éxito y no se guarda nada.
            if (request.form.get('hp_cita_zz') or '').strip():
                print("🤖 Solicitud de cita descartada: campo trampa relleno")
                flash(_t('¡Cita solicitada correctamente!'), 'success')
                return redirect(url_for('request_appointment'))

            # reCAPTCHA: NUNCA rechaza a la paciente (bloqueadores, Brave o celular con nota baja).
            # Si no se pudo verificar, la cita se guarda marcada, sin correo automático a ese correo,
            # y la doctora la confirma por teléfono.
            sin_verificar = False
            if RECAPTCHA_SITE_KEY and RECAPTCHA_SECRET_KEY:
                if not verificar_recaptcha(recaptcha_response):
                    sin_verificar = True
                    print("⚠️ Cita sin verificación reCAPTCHA: se guarda marcada para confirmar por teléfono")
            else:
                print("⚠️ reCAPTCHA no configurada, saltando validación")
            
            # Validaciones críticas
            if not all([first_name, last_name, phone]):
                flash(_t('Por favor, completa todos los campos obligatorios.'), 'danger')
                return _render_request_appointment(draft)

            # Email opcional (igual que con Sofía): si lo escriben, debe ser válido
            if email and not validate_email(email):
                flash(_t('El email no parece válido. Corrígelo o déjalo en blanco (es opcional).'), 'danger')
                return _render_request_appointment(draft)

            if len(first_name) > 50 or len(last_name) > 50:
                flash(_t('Los nombres no pueden exceder 50 caracteres.'), 'danger')
                return _render_request_appointment(draft)

            nombre_completo_check = f'{first_name} {last_name}'.strip()
            if re.search(r'\d', nombre_completo_check):
                flash(_t('El nombre no puede contener números.'), 'danger')
                return _render_request_appointment(draft)
            if re.search(r'[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]', phone or ''):
                flash(_t('El teléfono solo puede contener números.'), 'danger')
                return _render_request_appointment(draft)
            if not validate_phone(phone):
                flash(_t('Por favor, ingresa un teléfono válido (mínimo 10 dígitos).'), 'danger')
                return _render_request_appointment(draft)
            
            emergency_datetime = sanitize_input(request.form.get('emergency_datetime', ''))
            reason = sanitize_input(request.form.get('reason', ''))
            service_detail = None

            # Requerir fecha y hora para servicios normales (no emergencia)
            if appointment_type != "emergencia":
                if not appointment_date or not appointment_time:
                    flash(_t('Por favor, selecciona una fecha y hora para tu cita.'), 'danger')
                    return _render_request_appointment(draft)
                try:
                    from datetime import date
                    fecha_cita = date.fromisoformat(str(appointment_date)[:10])
                    hoy_rd = obtener_fecha_rd()
                    max_cita = fecha_maxima_cita_rd(hoy_rd)
                    if fecha_cita < hoy_rd:
                        flash(_t('La fecha preferida no puede ser anterior a hoy.'), 'danger')
                        return _render_request_appointment(draft)
                    if fecha_cita > max_cita:
                        flash(_t('La fecha preferida no puede ser más de {dias} días desde hoy.',
                                 dias=CITA_FECHA_MAX_DIAS), 'danger')
                        return _render_request_appointment(draft)
                    cfg_dia = horario_del_dia(fecha_cita.weekday())
                    if not cfg_dia or not cfg_dia.get('enabled') or fecha_bloqueada(fecha_cita):
                        flash(_t('Ese día no está disponible para citas. Elige otro día habilitado.'), 'warning')
                        return _render_request_appointment(draft)
                    slots_ok = generar_slots_horario(
                        cfg_dia['start_time'], cfg_dia['end_time'], cfg_dia.get('slot_minutes') or 30
                    )
                    hora_n = str(appointment_time or '')[:5]
                    if hora_n not in slots_ok:
                        flash(_t('Esa hora no está dentro del horario disponible para ese día.'), 'warning')
                        return _render_request_appointment(draft)
                except Exception:
                    flash(_t('Por favor, selecciona una fecha válida para tu cita.'), 'danger')
                    return _render_request_appointment(draft)
            
            # Verificar disponibilidad de horario (solo para citas normales con fecha y hora)
            if appointment_type != "emergencia" and appointment_date and appointment_time:
                conn = get_db_connection()
                cita_existente = conn.execute(
                    'SELECT id FROM appointments WHERE appointment_date = %s AND appointment_time = %s AND status != "cancelled"',
                    (appointment_date, appointment_time)
                ).fetchone()
                
                if cita_existente:
                    conn.close()
                    flash(_t('⚠️ Lo sentimos, ese horario ya está ocupado. Por favor selecciona otro horario.'), 'warning')
                    return _render_request_appointment(draft)
                
                conn.close()
            
            # Verificar disponibilidad de horario de emergencia
            if appointment_type == "emergencia" and emergency_datetime:
                # Extraer fecha y hora del datetime
                try:
                    from datetime import datetime
                    emergency_dt = datetime.strptime(emergency_datetime, '%Y-%m-%dT%H:%M')
                    emergency_date = emergency_dt.strftime('%Y-%m-%d')  # Mantener para SQL
                    emergency_time = emergency_dt.strftime('%H:%M')
                    
                    conn = get_db_connection()
                    cita_existente = conn.execute(
                        'SELECT id FROM appointments WHERE emergency_datetime LIKE %s AND status != "cancelled"',
                        (f'{emergency_date}%',)
                    ).fetchall()
                    
                    # Verificar si hay conflicto de horario (dentro de 30 minutos)
                    if cita_existente and len(cita_existente) > 0:
                        conn.close()
                        flash(_t('⚠️ Lo sentimos, ya hay una cita de emergencia cerca de ese horario. Por favor selecciona otro horario.'), 'warning')
                        return _render_request_appointment(draft)
                    
                    conn.close()
                except:
                    pass
            
            conn = get_db_connection()
            
            # Convertir campos vacíos a None (NULL en SQL)
            appointment_date_val = appointment_date if appointment_date else None
            appointment_time_val = appointment_time if appointment_time else None
            emergency_datetime_val = emergency_datetime if emergency_datetime else None
            reason_val = reason if reason else None
            email_val = email if email else None
            if sin_verificar:
                aviso = NOTA_SIN_VERIFICAR_CITA
                reason_val = f'{aviso} {reason_val}' if reason_val else aviso
            # Si la pidió en inglés o kreyòl, que la doctora sepa en qué idioma contactarla
            # (y los correos posteriores, enviados desde el panel, salen en ese idioma)
            nota_idioma = NOTAS_IDIOMA_CITA.get(_idioma_interfaz())
            if nota_idioma:
                reason_val = f'{nota_idioma} {reason_val}' if reason_val else nota_idioma

            conn.execute('''
                INSERT INTO appointments (first_name, last_name, email, phone, appointment_date, appointment_time, appointment_type, medical_insurance, emergency_datetime, reason)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ''', (first_name, last_name, email_val, phone, appointment_date_val, appointment_time_val, appointment_type, medical_insurance, emergency_datetime_val, reason_val))
            appointment_id = conn.lastrowid
            conn.commit()
            conn.close()

            # Consentimiento opcional: recordatorio anual de chequeo
            if request.form.get('annual_reminder_opt_in') in ('1', 'on', 'true', 'yes'):
                upsert_annual_reminder_opt_in(email_val, first_name, last_name, phone)

            tipo_paciente = service_detail or appointment_type or 'Consulta'
            if appointment_type == 'emergencia' and emergency_datetime_val:
                fecha_paciente = emergency_datetime_val
                hora_paciente = emergency_datetime_val
            else:
                fecha_paciente = appointment_date_val
                hora_paciente = appointment_time_val

            paciente_email_ok = False
            if not sin_verificar and email_val:
                print(f"\n📬 Enviando confirmación de solicitud al paciente: {email}")
                paciente_email_ok = enviar_email_confirmacion_cita(
                    email, first_name, last_name,
                    fecha_paciente, hora_paciente, tipo_paciente, 'pending', reason or None,
                    appointment_id=appointment_id, force=True,  # cita recién creada: nunca es duplicado
                    idioma=_idioma_interfaz(),
                )
                if not paciente_email_ok:
                    print(f"⚠️ Cita guardada pero confirmación NO enviada al paciente {email}")

            email_ok = enviar_email_cita(
                first_name, last_name, email, phone, appointment_date, appointment_time,
                appointment_type, medical_insurance, emergency_datetime, reason_val,
                appointment_id=appointment_id,
            )
            if not email_ok:
                print(f"⚠️ Cita guardada pero email NO enviado a {EMAIL_DESTINATARIO}")

            if sin_verificar or not email_val:
                flash(_t('¡Recibimos tu solicitud de cita! El consultorio te llamará o escribirá por WhatsApp para confirmarla.'),
                      'success')
            elif paciente_email_ok:
                flash(_t('¡Cita solicitada correctamente! Te enviamos un correo de confirmación.'), 'success')
            else:
                flash(_t('¡Cita solicitada correctamente! Si no recibes el correo en unos minutos, revisa spam o contáctanos.'), 'warning')
            return redirect(url_for('request_appointment'))

        except Exception as e:
            # Capturar cualquier error y mostrar un mensaje amigable al usuario
            print(f"❌ ERROR EN SOLICITAR CITA: {e}")
            import traceback
            traceback.print_exc()
            flash(_t('⚠️ Ocurrió un error al procesar tu solicitud. Por favor intenta nuevamente o contáctanos directamente.'), 'danger')
            return _render_request_appointment(draft)
    
    return _render_request_appointment()

# ============================================================================
# AUTENTICACIÓN Y GESTIÓN DE USUARIOS
# ============================================================================

@app.route('/login', methods=['GET', 'POST'])
def login():
    """Inicio de sesión para el panel de administración"""
    if current_user.is_authenticated:
        return redirect(url_for('admin'))
    
    if request.method == 'POST':
        # Rate limit manual para POST (5 intentos por 5 minutos)
        client_ip = request.remote_addr
        current_time = time.time()
        
        with rate_limit_lock:
            # Limpiar requests antiguos
            request_counts[f'{client_ip}_login'] = [
                req_time for req_time in request_counts.get(f'{client_ip}_login', [])
                if current_time - req_time < 300  # 5 minutos
            ]
            
            # Verificar límite
            if len(request_counts.get(f'{client_ip}_login', [])) >= 5:
                log_security_event('login_rate_limited', {'ip': client_ip})
                flash('⚠️ Demasiados intentos de inicio de sesión. Por favor espera 5 minutos.', 'error')
                return redirect(url_for('login'))
            
            # Agregar request actual
            if f'{client_ip}_login' not in request_counts:
                request_counts[f'{client_ip}_login'] = []
            request_counts[f'{client_ip}_login'].append(current_time)
        
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        remember = request.form.get('remember', False)
        
        if not email or not password:
            flash('Por favor ingresa email y contraseña', 'error')
            return redirect(url_for('login'))
        
        # Buscar usuario en la base de datos
        conn = get_db_connection()
        user_data = conn.execute(
            'SELECT id, nombre, email, password_hash, perfil, activo, password_temporal FROM usuarios WHERE email = %s',
            (email,)
        ).fetchone()
        conn.close()
        
        # Verificar usuario y contraseña
        if user_data and user_data['activo']:
            if check_password_hash(user_data['password_hash'], password):
                # Verificar si tiene contraseña temporal
                if user_data['password_temporal']:
                    # Guardar datos en sesión y redirigir a cambio de contraseña
                    session['cambio_password_usuario_id'] = user_data['id']
                    session['cambio_password_email'] = user_data['email']
                    flash('Debes cambiar tu contraseña temporal antes de continuar', 'warning')
                    return redirect(url_for('cambiar_password_obligatorio'))
                
                # Crear objeto usuario y hacer login
                user = User(
                    id=user_data['id'],
                    nombre=user_data['nombre'],
                    email=user_data['email'],
                    perfil=user_data['perfil']
                )
                
                # Marcar sesión como permanente para que persista
                session.permanent = True
                login_user(user, remember=True)
                
                # Actualizar last_login
                conn = get_db_connection()
                conn.execute('UPDATE usuarios SET last_login = %s WHERE id = %s',
                           (datetime.now(), user_data['id']))
                conn.commit()
                conn.close()
                
                # Redirigir a la página solicitada o al admin
                next_page = request.args.get('next')
                if next_page and next_page.startswith('/'):
                    return redirect(next_page)
                return redirect(url_for('admin'))
            else:
                log_security_event('login_failed', {'ip': client_ip, 'email': email, 'reason': 'bad_password'})
                flash('Contraseña incorrecta', 'error')
        else:
            log_security_event('login_failed', {'ip': client_ip, 'email': email, 'reason': 'user_not_found'})
            flash('Usuario no encontrado o inactivo', 'error')
        
        return redirect(url_for('login'))
    
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    """Cerrar sesión"""
    logout_user()
    flash('Sesión cerrada correctamente', 'success')
    return redirect(url_for('index'))

@app.route('/cambiar-password-obligatorio', methods=['GET', 'POST'])
def cambiar_password_obligatorio():
    """Cambiar contraseña temporal obligatoriamente"""
    # Verificar que hay datos en sesión
    usuario_id = session.get('cambio_password_usuario_id')
    email = session.get('cambio_password_email')
    
    if not usuario_id or not email:
        flash('Sesión inválida. Por favor inicia sesión nuevamente.', 'error')
        return redirect(url_for('login'))
    
    if request.method == 'POST':
        password_temporal = request.form.get('password_temporal', '')
        nueva_password = request.form.get('nueva_password', '')
        confirmar_password = request.form.get('confirmar_password', '')
        
        if not password_temporal or not nueva_password or not confirmar_password:
            flash('Todos los campos son obligatorios', 'error')
            return render_template('cambiar_password_obligatorio.html', email=email)
        
        if nueva_password != confirmar_password:
            flash('Las contraseñas nuevas no coinciden', 'error')
            return render_template('cambiar_password_obligatorio.html', email=email)
        
        # Validar fortaleza de la nueva contraseña
        errores = validar_password_segura(nueva_password)
        if errores:
            flash('La contraseña no cumple con los requisitos: ' + ', '.join(errores), 'error')
            return render_template('cambiar_password_obligatorio.html', email=email)
        
        # Verificar contraseña temporal
        conn = get_db_connection()
        user_data = conn.execute(
            'SELECT password_hash FROM usuarios WHERE id = %s',
            (usuario_id,)
        ).fetchone()
        
        if not user_data or not check_password_hash(user_data['password_hash'], password_temporal):
            conn.close()
            flash('La contraseña temporal es incorrecta', 'error')
            return render_template('cambiar_password_obligatorio.html', email=email)
        
        # Actualizar contraseña
        nueva_password_hash = generate_password_hash(nueva_password)
        conn.execute(
            'UPDATE usuarios SET password_hash = %s, password_temporal = 0 WHERE id = %s',
            (nueva_password_hash, usuario_id)
        )
        conn.commit()
        conn.close()
        
        # Limpiar sesión
        session.pop('cambio_password_usuario_id', None)
        session.pop('cambio_password_email', None)
        
        flash('Contraseña cambiada exitosamente. Por favor inicia sesión con tu nueva contraseña.', 'success')
        return redirect(url_for('login'))
    
    return render_template('cambiar_password_obligatorio.html', email=email)

@app.route('/solicitar-recuperacion', methods=['GET', 'POST'])
def solicitar_recuperacion():
    """Solicitar recuperación de contraseña"""
    if current_user.is_authenticated:
        return redirect(url_for('admin'))
    
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        
        if not email:
            flash('Por favor ingresa tu email', 'error')
            return redirect(url_for('solicitar_recuperacion'))
        
        # Buscar usuario
        conn = get_db_connection()
        user = conn.execute('SELECT id, nombre FROM usuarios WHERE email = %s AND activo = 1', (email,)).fetchone()
        
        if user:
            # Generar token de recuperación
            token = secrets.token_urlsafe(32)
            expiracion = datetime.now() + timedelta(hours=1)
            
            conn.execute(
                'UPDATE usuarios SET token_recuperacion = %s, token_expiracion = %s WHERE id = %s',
                (token, expiracion, user['id'])
            )
            conn.commit()
            
            # Enviar email con el link de recuperación
            link_recuperacion = url_for('recuperar_contrasena', token=token, _external=True)
            enviar_email_recuperacion(email, user['nombre'], link_recuperacion)
            
        conn.close()
        
        # Siempre mostrar el mismo mensaje (seguridad)
        flash('Si el email existe, recibirás un enlace de recuperación', 'info')
        return redirect(url_for('login'))
    
    return render_template('solicitar_recuperacion.html')

@app.route('/recuperar-contrasena/<token>', methods=['GET', 'POST'])
def recuperar_contrasena(token):
    """Cambiar contraseña con token de recuperación"""
    if current_user.is_authenticated:
        return redirect(url_for('admin'))
    
    # Verificar token
    conn = get_db_connection()
    user = conn.execute(
        'SELECT id, nombre, email FROM usuarios WHERE token_recuperacion = %s AND token_expiracion > %s AND activo = 1',
        (token, datetime.now())
    ).fetchone()
    
    if not user:
        conn.close()
        flash('Token inválido o expirado', 'error')
        return redirect(url_for('solicitar_recuperacion'))
    
    if request.method == 'POST':
        password = request.form.get('password', '')
        password_confirm = request.form.get('password_confirm', '')
        
        if not password or len(password) < 8:
            flash('La contraseña debe tener al menos 8 caracteres', 'error')
            return redirect(url_for('recuperar_contrasena', token=token))
        
        if password != password_confirm:
            flash('Las contraseñas no coinciden', 'error')
            return redirect(url_for('recuperar_contrasena', token=token))
        
        # Actualizar contraseña
        password_hash = generate_password_hash(password)
        conn.execute(
            'UPDATE usuarios SET password_hash = %s, token_recuperacion = NULL, token_expiracion = NULL WHERE id = %s',
            (password_hash, user['id'])
        )
        conn.commit()
        conn.close()
        
        flash('Contraseña actualizada correctamente. Ya puedes iniciar sesión', 'success')
        return redirect(url_for('login'))
    
    conn.close()
    return render_template('recuperar_contrasena.html', token=token, user=user)

@app.route('/admin')
@login_required
def admin():
    """Panel de inicio: agenda de hoy y mañana, citas por confirmar y accesos.
    Sin caché: el caché anterior no distinguía usuarios y mostraba datos viejos tras confirmar citas."""
    hoy_rd = obtener_fecha_rd()
    manana_rd = hoy_rd + timedelta(days=1)
    hoy_s, manana_s = hoy_rd.strftime('%Y-%m-%d'), manana_rd.strftime('%Y-%m-%d')
    hasta_s = (hoy_rd + timedelta(days=7)).strftime('%Y-%m-%d')

    citas_hoy, citas_manana, por_confirmar, proximas = [], [], [], []
    total_pendientes, articulos_por_revisar = 0, 0
    if current_user.perfil == 'Administrador':
        conn = get_db_connection()
        try:
            def _del_dia(dia):
                return conn.execute(
                    "SELECT * FROM appointments WHERE appointment_date = %s AND status IN ('pending', 'confirmed', 'completed') "
                    "ORDER BY appointment_time", (dia,)).fetchall() or []
            citas_hoy = _del_dia(hoy_s)
            citas_manana = _del_dia(manana_s)
            # Por confirmar: primero las más cercanas; las de fechas ya pasadas al final
            por_confirmar = conn.execute(
                "SELECT * FROM appointments WHERE status = 'pending' "
                "ORDER BY (appointment_date IS NULL OR appointment_date < %s), appointment_date, appointment_time, created_at DESC "
                "LIMIT 8", (hoy_s,)).fetchall() or []
            fila = conn.execute("SELECT COUNT(*) AS n FROM appointments WHERE status = 'pending'").fetchone()
            total_pendientes = int((fila or {}).get('n') or 0)
            proximas = conn.execute(
                "SELECT * FROM appointments WHERE status = 'confirmed' AND appointment_date > %s AND appointment_date <= %s "
                "ORDER BY appointment_date, appointment_time LIMIT 8", (manana_s, hasta_s)).fetchall() or []
            citas_hoy = _anotar_tipo_paciente(citas_hoy, conn)
            citas_manana = _anotar_tipo_paciente(citas_manana, conn)
            por_confirmar = _anotar_tipo_paciente(por_confirmar, conn)
            proximas = _anotar_tipo_paciente(proximas, conn)
            try:
                fila = _art_sql(conn, "SELECT COUNT(*) AS n FROM articulos WHERE estado = 'borrador'").fetchone()
                articulos_por_revisar = int((fila or {}).get('n') or 0)
            except Exception:
                articulos_por_revisar = 0
        finally:
            conn.close()

    return render_template(
        'admin.html',
        citas_hoy=citas_hoy,
        citas_manana=citas_manana,
        por_confirmar=por_confirmar,
        total_pendientes=total_pendientes,
        proximas=proximas,
        articulos_por_revisar=articulos_por_revisar,
        total_visitas=get_visit_count() if current_user.perfil == 'Administrador' else 0,
        hoy_rd=hoy_rd,
        manana_rd=manana_rd,
        # Límites del calendario de "Reprogramar" en la ventana de detalles
        fecha_hoy_rd=hoy_s,
        fecha_max_cita=fecha_maxima_cita_rd(hoy_rd).strftime('%Y-%m-%d'),
    )

_FILTROS_ESTADO_CITAS = ('todas', 'pending', 'confirmed', 'completed', 'cancelled')


def _redirect_admin_appointments():
    """Vuelve a la lista de citas manteniendo el filtro de estado que estaba activo.
    Si el cambio se hizo desde la ventana de detalles del panel (volver=panel), regresa al panel."""
    if (request.form.get('volver') or '').strip() == 'panel':
        return redirect(url_for('admin'))
    estado = (request.form.get('estado') or request.args.get('estado') or '').strip().lower()
    periodo = (request.form.get('periodo') or request.args.get('periodo') or '').strip().lower()
    params = {}
    if estado in _FILTROS_ESTADO_CITAS:
        params['estado'] = estado
    if periodo == 'todo':
        params['periodo'] = 'todo'
    return redirect(url_for('admin_appointments', **params))


# La lista de citas muestra solo los últimos 30 días (las citas futuras siempre aparecen)
_DIAS_CITAS_RECIENTES = 30


@app.route('/admin/appointments')
@login_required
def admin_appointments():
    """Gestión de citas"""
    hoy_rd = obtener_fecha_rd()
    ver_todo = (request.args.get('periodo') or '').strip().lower() == 'todo'
    desde = hoy_rd - timedelta(days=_DIAS_CITAS_RECIENTES)
    desde_str = desde.strftime('%Y-%m-%d')

    conn = get_db_connection()
    if ver_todo:
        appointments = conn.execute('SELECT * FROM appointments ORDER BY created_at DESC').fetchall()
        ocultas = 0
    else:
        appointments = conn.execute(
            'SELECT * FROM appointments '
            'WHERE created_at >= %s OR appointment_date >= %s '
            'ORDER BY created_at DESC',
            (desde_str, desde_str),
        ).fetchall()
        total = conn.execute('SELECT COUNT(*) AS n FROM appointments').fetchone()
        ocultas = max(0, int((total or {}).get('n') or 0) - len(appointments))
    appointments = _anotar_tipo_paciente(appointments, conn)
    conn.close()

    max_cita = fecha_maxima_cita_rd(hoy_rd)
    # Por defecto la página abre filtrada en Pendientes
    estado = (request.args.get('estado') or 'pending').strip().lower()
    if estado not in _FILTROS_ESTADO_CITAS:
        estado = 'pending'
    return render_template(
        'admin_appointments.html',
        appointments=appointments,
        estado_actual=estado,
        ver_todo=ver_todo,
        citas_ocultas=ocultas,
        desde_citas=desde,
        fecha_hoy_rd=hoy_rd.strftime('%Y-%m-%d'),
        fecha_max_cita=max_cita.strftime('%Y-%m-%d'),
    )

@app.route('/admin/horario-citas', methods=['GET', 'POST'])
@login_required
def admin_horario_citas():
    """Configurar días de la semana y rangos de hora disponibles para citas."""
    _ensure_appointment_weekly_schedule()

    if request.method == 'POST':
        conn = get_db_connection()
        try:
            for day in range(7):
                enabled = 1 if request.form.get(f'enabled_{day}') == '1' else 0
                start = (request.form.get(f'start_{day}') or '09:00').strip()[:5]
                end = (request.form.get(f'end_{day}') or '17:00').strip()[:5]
                try:
                    slot = int(request.form.get(f'slot_{day}') or 30)
                except ValueError:
                    slot = 30
                slot = max(5, min(120, slot))
                # Validar formato HH:MM
                from datetime import datetime as dt
                try:
                    dt.strptime(start, '%H:%M')
                    dt.strptime(end, '%H:%M')
                except ValueError:
                    flash(f'Horario inválido en {DIAS_SEMANA_ES[day]}. Usa formato HH:MM.', 'warning')
                    conn.close()
                    return redirect(url_for('admin_horario_citas'))
                if enabled and end < start:
                    flash(f'En {DIAS_SEMANA_ES[day]}, la hora fin debe ser ≥ hora inicio.', 'warning')
                    conn.close()
                    return redirect(url_for('admin_horario_citas'))
                conn.execute('''
                    INSERT INTO appointment_weekly_schedule
                        (day_of_week, enabled, start_time, end_time, slot_minutes)
                    VALUES (%s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        enabled = VALUES(enabled),
                        start_time = VALUES(start_time),
                        end_time = VALUES(end_time),
                        slot_minutes = VALUES(slot_minutes)
                ''', (day, enabled, start, end, slot))
            conn.commit()
            _vaciar_aviso_agenda()
            flash('Horario de citas guardado. El formulario público ya lo usará.', 'success')
        except Exception as e:
            print(f"❌ Error guardando horario semanal: {e}")
            flash('No se pudo guardar el horario. Intenta de nuevo.', 'danger')
        finally:
            conn.close()
        return redirect(url_for('admin_horario_citas'))

    hoy = obtener_fecha_rd()
    return render_template(
        'admin_horario_citas.html',
        schedule=obtener_horario_semanal_citas(),
        hint=texto_hint_dias_habiles(),
        bloqueos=_bloqueos_con_citas(obtener_bloqueos(hoy)),
        fecha_hoy_rd=hoy.isoformat(),
    )


def _bloqueos_con_citas(bloqueos):
    """Añade a cada bloqueo su texto de fechas y las citas activas que caen dentro (para reprogramarlas)."""
    if not bloqueos:
        return []
    conn = get_db_connection()
    try:
        for b in bloqueos:
            if b['inicio'] == b['fin']:
                b['texto'] = _fecha_larga_es(b['inicio']).capitalize()
            else:
                b['texto'] = f"Del {_fecha_larga_es(b['inicio'])} al {_fecha_larga_es(b['fin'])}"
            b['dias'] = (b['fin'] - b['inicio']).days + 1
            try:
                rows = conn.execute(
                    '''SELECT id, first_name, last_name, appointment_date, appointment_time, status
                       FROM appointments
                       WHERE appointment_date BETWEEN %s AND %s
                         AND status IN ('pending', 'confirmed')
                       ORDER BY appointment_date ASC, appointment_time ASC''',
                    (b['inicio'].isoformat(), b['fin'].isoformat()),
                ).fetchall() or []
            except Exception as e:
                print(f"⚠️ _bloqueos_con_citas: {e}")
                rows = []
            citas = []
            for r in rows:
                raw = r.get('appointment_time')
                if isinstance(raw, timedelta):
                    s = int(raw.total_seconds())
                    hhmm = f'{s // 3600:02d}:{(s % 3600) // 60:02d}'
                else:
                    hhmm = str(raw or '')[:5]
                f = _a_fecha(r.get('appointment_date'))
                citas.append({
                    'id': r['id'],
                    'nombre': f"{(r.get('first_name') or '').strip()} {(r.get('last_name') or '').strip()}".strip(),
                    'fecha': _fecha_larga_es(f) if f else '',
                    'hora': chatbot_sofia.hora_12(hhmm) if hhmm else '',
                    'estado': 'confirmada' if r.get('status') == 'confirmed' else 'pendiente',
                })
            b['citas'] = citas
    finally:
        conn.close()
    return bloqueos


@app.route('/admin/horario-citas/bloquear', methods=['POST'])
@login_required
def admin_bloquear_fecha():
    """Bloquea un día o un rango de días: nadie puede agendar ahí (formulario, Sofía, reagendar)."""
    from datetime import date as _date
    hoy = obtener_fecha_rd()
    try:
        inicio = _date.fromisoformat((request.form.get('fecha_inicio') or '').strip()[:10])
    except ValueError:
        flash('Elige la fecha que quieres bloquear.', 'warning')
        return redirect(url_for('admin_horario_citas') + '#dias-bloqueados')
    fin_raw = (request.form.get('fecha_fin') or '').strip()[:10]
    try:
        fin = _date.fromisoformat(fin_raw) if fin_raw else inicio
    except ValueError:
        fin = inicio
    motivo = (request.form.get('motivo') or '').strip()[:150]
    if inicio < hoy:
        flash('No se puede bloquear una fecha que ya pasó.', 'warning')
    elif fin < inicio:
        flash('La fecha "hasta" debe ser igual o posterior a la fecha "desde".', 'warning')
    elif (fin - inicio).days + 1 > BLOQUEO_MAX_DIAS:
        flash(f'Puedes bloquear como máximo {BLOQUEO_MAX_DIAS} días seguidos.', 'warning')
    else:
        _ensure_appointment_blocked_dates()
        conn = get_db_connection()
        try:
            conn.execute(
                'INSERT INTO appointment_blocked_dates (fecha_inicio, fecha_fin, motivo, creado_por) '
                'VALUES (%s, %s, %s, %s)',
                (inicio.isoformat(), fin.isoformat(), motivo or None, (getattr(current_user, 'email', '') or '')[:255] or None),
            )
            conn.commit()
            _vaciar_aviso_agenda()
            if inicio == fin:
                flash(f'Listo: el {_fecha_larga_es(inicio)} ya no aparece disponible para citas.', 'success')
            else:
                flash(f'Listo: del {_fecha_larga_es(inicio)} al {_fecha_larga_es(fin)} '
                      f'ya no aparecen disponibles para citas.', 'success')
        except Exception as e:
            print(f"❌ Error bloqueando fecha: {e}")
            flash('No se pudo bloquear la fecha. Intenta de nuevo.', 'danger')
        finally:
            conn.close()
    return redirect(url_for('admin_horario_citas') + '#dias-bloqueados')


@app.route('/admin/horario-citas/desbloquear/<int:bloqueo_id>', methods=['POST'])
@login_required
def admin_desbloquear_fecha(bloqueo_id):
    _ensure_appointment_blocked_dates()
    conn = get_db_connection()
    try:
        conn.execute('DELETE FROM appointment_blocked_dates WHERE id = %s', (bloqueo_id,))
        conn.commit()
        _vaciar_aviso_agenda()
        flash('Bloqueo quitado: esas fechas vuelven a estar disponibles según el horario semanal.', 'success')
    except Exception as e:
        print(f"❌ Error quitando bloqueo: {e}")
        flash('No se pudo quitar el bloqueo. Intenta de nuevo.', 'danger')
    finally:
        conn.close()
    return redirect(url_for('admin_horario_citas') + '#dias-bloqueados')

@app.route('/admin/recordatorios-anuales', methods=['GET', 'POST'])
@login_required
def admin_recordatorios_anuales():
    """Vista previa y envío: recordatorios anuales + recordatorios 24h previos a cita."""
    resultado_24h = None
    if request.method == 'POST':
        accion = (request.form.get('accion') or '').strip()
        if accion == 'enviar':
            resultado = procesar_recordatorios_anuales(dry_run=False)
            flash(
                f"Recordatorios anuales enviados: {len(resultado['enviados'])}. "
                f"Fallidos: {len(resultado['fallidos'])}.",
                'success' if not resultado['fallidos'] else 'warning'
            )
        elif accion == 'enviar_24h':
            resultado_24h = procesar_recordatorios_cita_24h(dry_run=False)
            flash(
                f"Recordatorios 24h enviados: {len(resultado_24h['enviados'])}. "
                f"Fallidos: {len(resultado_24h['fallidos'])}.",
                'success' if not resultado_24h['fallidos'] else 'warning'
            )
            resultado = procesar_recordatorios_anuales(dry_run=True)
        elif accion == 'prueba':
            to_email = (request.form.get('test_email') or '').strip().lower()
            prueba = enviar_correos_prueba(to_email)
            if prueba['ok']:
                flash(f'Correo de prueba enviado a {to_email} (1 aviso con Confirmar/Cancelar).', 'success')
            else:
                flash(prueba.get('error') or 'No se pudo enviar la prueba.', 'warning')
            resultado = procesar_recordatorios_anuales(dry_run=True)
        else:
            resultado = procesar_recordatorios_anuales(dry_run=True)
    else:
        resultado = procesar_recordatorios_anuales(dry_run=True)

    if resultado_24h is None:
        resultado_24h = procesar_recordatorios_cita_24h(dry_run=True)

    opt_in_list = listar_opt_in_recordatorio_anual()

    return render_template(
        'admin_recordatorios_anuales.html',
        resultado=resultado,
        resultado_24h=resultado_24h,
        opt_in_list=opt_in_list,
        min_days=ANNUAL_REMINDER_MIN_DAYS,
        extra_days=ANNUAL_REMINDER_EXTRA_DAYS,
        manana_rd=(obtener_fecha_rd() + timedelta(days=1)).strftime('%d/%m/%Y'),
    )

@app.route('/cita/accion/<token>', methods=['GET', 'POST'])
def cita_accion_email(token):
    """Confirmar o cancelar cita desde el correo de la doctora (enlace firmado)."""
    appointment_id, action = _cita_accion_from_token(token)
    if action == 'expired':
        return render_template(
            'cita_accion_email.html',
            state='expired',
            appointment=None,
            action=None,
        ), 410
    if not appointment_id or not action:
        return render_template(
            'cita_accion_email.html',
            state='invalid',
            appointment=None,
            action=None,
        ), 400

    conn = get_db_connection()
    appointment = conn.execute(
        'SELECT * FROM appointments WHERE id = %s',
        (appointment_id,)
    ).fetchone()
    conn.close()
    if not appointment:
        return render_template(
            'cita_accion_email.html',
            state='not_found',
            appointment=None,
            action=action,
        ), 404

    if request.method == 'POST':
        result = aplicar_accion_cita_desde_email(appointment_id, action)
        if not result['ok']:
            return render_template(
                'cita_accion_email.html',
                state=result.get('error') or 'error',
                appointment=result.get('appointment') or appointment,
                action=action,
            )
        return render_template(
            'cita_accion_email.html',
            state='done',
            appointment=result['appointment'],
            action=action,
            already=result.get('already', False),
        )

    return render_template(
        'cita_accion_email.html',
        state='confirm',
        appointment=appointment,
        action=action,
    )

@app.route('/recordatorio/baja/<token>', methods=['GET', 'POST'])
def recordatorio_baja(token):
    """Cancelar recordatorios anuales (enlace del correo)."""
    email = _followup_email_from_token(token)
    if not email:
        return render_template('recordatorio_baja.html', ok=False, email=None, done=False), 400

    if request.method == 'POST' or request.args.get('confirm') == '1':
        unsubscribe_annual_reminder(email)
        return render_template('recordatorio_baja.html', ok=True, email=email, done=True)

    return render_template('recordatorio_baja.html', ok=True, email=email, done=False)

@app.route('/cron/recordatorios-anuales', methods=['GET', 'POST'])
def cron_recordatorios_anuales():
    """
    Endpoint para cron (Railway/GitHub Actions).
    Auth: header X-Cron-Secret o ?key= igual a CRON_SECRET.
    """
    if not CRON_SECRET:
        return jsonify({'ok': False, 'error': 'CRON_SECRET no configurado'}), 503
    provided = (
        request.headers.get('X-Cron-Secret')
        or request.args.get('key')
        or request.form.get('key')
        or ''
    ).strip()
    if not provided or len(provided) != len(CRON_SECRET) or not secrets.compare_digest(provided, CRON_SECRET):
        return jsonify({'ok': False, 'error': 'No autorizado'}), 401

    dry_run = str(request.args.get('dry_run', '0')).lower() in ('1', 'true', 'yes')
    resultado = procesar_recordatorios_anuales(dry_run=dry_run)
    return jsonify({
        'ok': True,
        'dry_run': resultado['dry_run'],
        'candidatas': len(resultado['candidatas']),
        'enviados': len(resultado['enviados']),
        'fallidos': len(resultado['fallidos']),
        'emails_enviados': resultado['enviados'],
        'emails_fallidos': resultado['fallidos'],
    })

@app.route('/cron/recordatorios-cita-24h', methods=['GET', 'POST'])
def cron_recordatorios_cita_24h():
    """
    Cron diario: recordatorio a pacientes con cita confirmada para mañana (RD).
    Auth: header X-Cron-Secret o ?key= igual a CRON_SECRET.
    """
    if not CRON_SECRET:
        return jsonify({'ok': False, 'error': 'CRON_SECRET no configurado'}), 503
    provided = (
        request.headers.get('X-Cron-Secret')
        or request.args.get('key')
        or request.form.get('key')
        or ''
    ).strip()
    if not provided or len(provided) != len(CRON_SECRET) or not secrets.compare_digest(provided, CRON_SECRET):
        return jsonify({'ok': False, 'error': 'No autorizado'}), 401

    dry_run = str(request.args.get('dry_run', '0')).lower() in ('1', 'true', 'yes')
    resultado = procesar_recordatorios_cita_24h(dry_run=dry_run)
    return jsonify({
        'ok': True,
        'dry_run': resultado['dry_run'],
        'candidatas': len(resultado['candidatas']),
        'enviados': len(resultado['enviados']),
        'fallidos': len(resultado['fallidos']),
        'emails_enviados': resultado['enviados'],
        'emails_fallidos': resultado['fallidos'],
    })

def _cron_autorizado():
    """Misma autenticación que los otros /cron: header X-Cron-Secret o ?key= igual a CRON_SECRET."""
    if not CRON_SECRET:
        return jsonify({'ok': False, 'error': 'CRON_SECRET no configurado'}), 503
    provided = (request.headers.get('X-Cron-Secret') or request.args.get('key')
                or request.form.get('key') or '').strip()
    if not provided or len(provided) != len(CRON_SECRET) or not secrets.compare_digest(provided, CRON_SECRET):
        return jsonify({'ok': False, 'error': 'No autorizado'}), 401
    return None


def _email_html_desde_texto(texto):
    """Texto plano con **negritas** y saltos de línea -> HTML seguro para correo."""
    s = str(escape(texto or ''))
    s = re.sub(r'\*\*([^*\n]{1,200})\*\*', r'<strong>\1</strong>', s).replace('*', '')
    return s.replace('\n', '<br>')


def _envoltura_email(titulo, cuerpo_html):
    return f'''<div style="font-family:Arial,Helvetica,sans-serif;max-width:640px;margin:0 auto;color:#2E2A2C;">
      <div style="background:linear-gradient(135deg,#8B5A6B 0%,#6B3A4B 100%);color:#fff;padding:18px 22px;border-radius:12px 12px 0 0;">
        <div style="font-size:18px;font-weight:bold;">{escape(titulo)}</div>
        <div style="font-size:13px;opacity:.9;">Consultorio Dra. Shirley Ramírez</div>
      </div>
      <div style="border:1px solid #E8D5DA;border-top:none;padding:18px 22px;border-radius:0 0 12px 12px;line-height:1.5;font-size:14px;">
        {cuerpo_html}
      </div></div>'''


def generar_resumen_diario():
    """Citas de hoy, pendientes de confirmar y actividad de Sofía (últimas 24 h)."""
    hoy = obtener_fecha_rd()
    conn = get_db_connection()
    try:
        citas_hoy = conn.execute('''
            SELECT first_name, last_name, phone, appointment_date, appointment_time, status, reason
            FROM appointments WHERE appointment_date = %s AND status != %s
            ORDER BY appointment_time ASC''', (hoy.isoformat(), 'cancelled')).fetchall() or []
        pendientes = conn.execute('''
            SELECT first_name, last_name, appointment_date, appointment_time
            FROM appointments WHERE status = %s AND appointment_date >= %s
            ORDER BY appointment_date ASC, appointment_time ASC LIMIT 15''', ('pending', hoy.isoformat())).fetchall() or []
        total_pend = conn.execute('''SELECT COUNT(*) AS n FROM appointments
            WHERE status = %s AND appointment_date >= %s''', ('pending', hoy.isoformat())).fetchone()
        citas_sofia = conn.execute('''SELECT COUNT(*) AS n FROM appointments
            WHERE reason LIKE %s AND created_at >= NOW() - INTERVAL 1 DAY''', ('%' + MOTIVO_CITA_CHAT,)).fetchone()
        try:
            convs = conn.execute('''SELECT COUNT(*) AS n FROM sofia_conversaciones
                WHERE turnos_paciente > 0 AND updated_at >= NOW() - INTERVAL 1 DAY''').fetchone()
        except Exception:
            convs = None
    finally:
        conn.close()

    n = lambda r: (r.get('n') if isinstance(r, dict) else (r[0] if r else 0)) or 0
    estados = {'pending': 'Pendiente', 'confirmed': 'Confirmada', 'completed': 'Completada'}

    def fila(c, con_fecha=False):
        f, h = _formato_fecha_hora_cita(c.get('appointment_date'), c.get('appointment_time'))
        nombre = escape(f"{c.get('first_name') or ''} {c.get('last_name') or ''}".strip())
        cuando = f"{f} {h}" if con_fecha else (h or '—')
        extra = ''
        if not con_fecha:
            extra = f" · {estados.get(c.get('status'), c.get('status'))}"
            if (c.get('reason') or '').endswith(MOTIVO_CITA_CHAT):
                extra += ' · <em>vía Sofía</em>'
        return f"<li><strong>{escape(cuando)}</strong> — {nombre}{extra}</li>"

    partes = [f"<p><strong>{hoy.strftime('%d/%m/%Y')}</strong></p>"]
    partes.append(f"<h3 style='color:#6B3A4B;margin:16px 0 6px;'>Citas de hoy ({len(citas_hoy)})</h3>")
    partes.append('<ul>' + ''.join(fila(c) for c in citas_hoy) + '</ul>' if citas_hoy else '<p>No hay citas para hoy.</p>')
    partes.append(f"<h3 style='color:#6B3A4B;margin:16px 0 6px;'>Pendientes de confirmar ({n(total_pend)})</h3>")
    if pendientes:
        partes.append('<ul>' + ''.join(fila(c, True) for c in pendientes) + '</ul>')
        if n(total_pend) > len(pendientes):
            partes.append(f"<p>… y {n(total_pend) - len(pendientes)} más.</p>")
    else:
        partes.append('<p>No hay citas pendientes de confirmar.</p>')
    partes.append("<h3 style='color:#6B3A4B;margin:16px 0 6px;'>Sofía (últimas 24 horas)</h3>")
    partes.append(f"<p>Conversaciones con pacientes: <strong>{n(convs) if convs else 'sin datos'}</strong><br>"
                  f"Citas agendadas por Sofía: <strong>{n(citas_sofia)}</strong></p>")
    try:
        panel = f"{_canonical_base_url()}{url_for('admin_appointments')}"
        partes.append(f"<p><a href='{panel}' style='color:#8B5A6B;font-weight:bold;'>Abrir el panel de citas</a></p>")
    except Exception:
        pass
    return {
        'citas_hoy': len(citas_hoy), 'pendientes': n(total_pend),
        'citas_sofia_24h': n(citas_sofia), 'conversaciones_24h': n(convs) if convs else None,
        'html': _envoltura_email('Resumen del día', ''.join(partes)),
    }


@app.route('/cron/resumen-diario', methods=['GET', 'POST'])
def cron_resumen_diario():
    """Cron diario (mañana): resumen para la doctora. ?dry_run=1 para ver sin enviar."""
    error = _cron_autorizado()
    if error:
        return error
    dry_run = str(request.args.get('dry_run', '0')).lower() in ('1', 'true', 'yes')
    r = generar_resumen_diario()
    info = {k: v for k, v in r.items() if k != 'html'}
    if dry_run:
        return jsonify({'ok': True, 'dry_run': True, **info})
    if _ya_se_envio_email_cita(None, EMAIL_DESTINATARIO, 'resumen_diario', horas=20):
        return jsonify({'ok': True, 'omitido': 'ya enviado hoy', **info})
    ok = send_email_api(to_email=EMAIL_DESTINATARIO,
                        subject=f"Resumen del día: {r['citas_hoy']} cita(s) hoy, {r['pendientes']} por confirmar",
                        html_content=r['html'])
    if ok:
        _registrar_email_cita_enviado(None, EMAIL_DESTINATARIO, 'resumen_diario')
    return jsonify({'ok': bool(ok), 'enviado': bool(ok), **info})


def generar_informe_sofia_semanal(llamar_ia=True):
    """Estadísticas + análisis de Claude de las conversaciones anónimas de los últimos 7 días."""
    _preparar_tablas_nuevas()
    conn = get_db_connection()
    try:
        conn.execute('DELETE FROM sofia_conversaciones WHERE updated_at < NOW() - INTERVAL 90 DAY')
        conn.commit()
        filas = conn.execute('''
            SELECT pagina, mensajes, turnos_paciente, cita_creada FROM sofia_conversaciones
            WHERE turnos_paciente > 0 AND updated_at >= NOW() - INTERVAL 7 DAY
            ORDER BY updated_at DESC LIMIT 200''').fetchall() or []
    finally:
        conn.close()

    g = lambda r, k, i: r.get(k) if isinstance(r, dict) else r[i]
    total = len(filas)
    con_cita = sum(1 for r in filas if g(r, 'cita_creada', 3))
    paginas = {}
    for r in filas:
        p = g(r, 'pagina', 0) or '(desconocida)'
        paginas[p] = paginas.get(p, 0) + 1
    stats = {
        'conversaciones': total,
        'con_cita_agendada': con_cita,
        'porcentaje_que_agenda': round(100 * con_cita / total, 1) if total else 0,
        'mensajes_promedio_del_paciente': round(sum(g(r, 'turnos_paciente', 2) or 0 for r in filas) / total, 1) if total else 0,
        'paginas_donde_empezaron': dict(sorted(paginas.items(), key=lambda x: -x[1])[:6]),
    }

    bloques, largo = [], 0
    for i, r in enumerate(filas, 1):
        try:
            msgs = json.loads(g(r, 'mensajes', 1) or '[]')
        except ValueError:
            continue
        lineas = [f"--- Conversación {i} (página {g(r, 'pagina', 0) or '?'}, cita: {'sí' if g(r, 'cita_creada', 3) else 'no'})"]
        for m in msgs:
            quien = 'Paciente' if m.get('role') == 'user' else 'Sofía'
            lineas.append(f"{quien}: {str(m.get('content', ''))[:300]}")
        bloque = '\n'.join(lineas)[:1500]
        if largo + len(bloque) > 120000:
            break
        bloques.append(bloque)
        largo += len(bloque)

    texto = None
    if llamar_ia and total and chatbot_sofia.disponible():
        try:
            texto = chatbot_sofia.generar_informe('\n\n'.join(bloques), stats)
        except Exception as e:
            print(f"❌ Informe semanal de Sofía: {e}")

    resumen = (f"Conversaciones con pacientes: **{total}**\n"
               f"Terminaron en cita agendada: **{con_cita}** ({stats['porcentaje_que_agenda']} %)\n"
               f"Mensajes promedio por paciente: {stats['mensajes_promedio_del_paciente']}\n")
    if not total:
        cuerpo = resumen + "\nEsta semana no hubo conversaciones con Sofía."
    elif texto:
        cuerpo = resumen + "\n" + texto
    else:
        cuerpo = resumen + "\nNo se pudo generar el análisis automático esta semana."
    cuerpo += ("\n\nLas conversaciones se guardan sin correos, teléfonos ni nombres y se borran "
               "a los 90 días.")
    return {'stats': stats, 'html': _envoltura_email('Informe semanal de Sofía', _email_html_desde_texto(cuerpo))}


@app.route('/cron/informe-sofia-semanal', methods=['GET', 'POST'])
def cron_informe_sofia_semanal():
    """Cron semanal: análisis de las conversaciones de Sofía. ?dry_run=1 = solo estadísticas."""
    error = _cron_autorizado()
    if error:
        return error
    dry_run = str(request.args.get('dry_run', '0')).lower() in ('1', 'true', 'yes')
    r = generar_informe_sofia_semanal(llamar_ia=not dry_run)
    if dry_run:
        return jsonify({'ok': True, 'dry_run': True, 'stats': r['stats']})
    if _ya_se_envio_email_cita(None, EMAIL_DESTINATARIO, 'informe_sofia', horas=24 * 6):
        return jsonify({'ok': True, 'omitido': 'ya enviado esta semana', 'stats': r['stats']})
    ok = send_email_api(to_email=EMAIL_DESTINATARIO,
                        subject=f"Informe semanal de Sofía: {r['stats']['conversaciones']} conversaciones, "
                                f"{r['stats']['con_cita_agendada']} citas",
                        html_content=r['html'])
    if ok:
        _registrar_email_cita_enviado(None, EMAIL_DESTINATARIO, 'informe_sofia')
    return jsonify({'ok': bool(ok), 'enviado': bool(ok), 'stats': r['stats']})


# ===================== Artículos para Google (borradores de Claude) =====================
# Claude escribe borradores; NADA se publica hasta que la doctora lo aprueba en /admin/articulos.
ARTICULOS_MAX_PENDIENTES = 4          # el cron no genera más si ya hay 4 borradores sin revisar
_ARTICULOS_CACHE = {'t': 0.0, 'v': False}


def _art_sql(conn, query, params=()):
    """Ejecuta con el cursor directo: el wrapper duplica los '%' del texto y los artículos pueden llevarlos."""
    _preparar_tablas_nuevas()
    cur = conn.cursor()
    cur.execute(query, params)
    return cur


def _hay_articulos_publicados():
    """Para mostrar el enlace 'Artículos' en el pie de página (cacheado 5 min)."""
    import time
    ahora = time.time()
    if ahora - _ARTICULOS_CACHE['t'] < 300:
        return _ARTICULOS_CACHE['v']
    valor = _ARTICULOS_CACHE['v']
    try:
        conn = get_db_connection()
        try:
            valor = bool(_art_sql(conn, "SELECT 1 FROM articulos WHERE estado = 'publicado' LIMIT 1").fetchone())
        finally:
            conn.close()
    except Exception:
        pass
    _ARTICULOS_CACHE.update(t=ahora, v=valor)
    return valor


def _articulo_desde_fila(fila):
    if not fila:
        return None
    a = dict(fila)
    for k in ('preguntas', 'puntos_revisar'):
        try:
            a[k] = json.loads(a.get(k) or '[]')
        except ValueError:
            a[k] = []
    return a


def _articulos_titulos_existentes(conn):
    filas = _art_sql(conn, "SELECT titulo, tema FROM articulos "
                           "WHERE estado IN ('generando', 'borrador', 'publicado')").fetchall() or []
    return list(articulos_ia.PAGINAS_EXISTENTES) + [f['titulo'] or f['tema'] for f in filas if (f['titulo'] or f['tema'])]


def _preguntas_pacientes_sofia(dias=30, max_chars=30000):
    """Solo lo que escribieron las pacientes a Sofía (ya guardado sin datos de contacto)."""
    conn = get_db_connection()
    try:
        filas = _art_sql(conn, '''SELECT mensajes FROM sofia_conversaciones
            WHERE turnos_paciente > 0 AND updated_at >= NOW() - INTERVAL %s DAY
            ORDER BY updated_at DESC LIMIT 300''', (int(dias),)).fetchall() or []
    finally:
        conn.close()
    lineas, largo = [], 0
    for f in filas:
        try:
            msgs = json.loads(f['mensajes'] or '[]')
        except ValueError:
            continue
        for m in msgs:
            if m.get('role') != 'user':
                continue
            t = re.sub(r'\s+', ' ', str(m.get('content') or '')).strip()
            if len(t) < 8 or t.startswith('(El paciente abrió'):
                continue
            t = '- ' + t[:300]
            if largo + len(t) > max_chars:
                return '\n'.join(lineas)
            lineas.append(t)
            largo += len(t) + 1
    return '\n'.join(lineas)


def _slug_disponible(conn, slug, excluir_id=None):
    base = articulos_ia.slugify(slug)
    candidato, i = base, 2
    while True:
        fila = _art_sql(conn, "SELECT id FROM articulos WHERE slug = %s", (candidato,)).fetchone()
        if not fila or fila['id'] == excluir_id:
            return candidato
        candidato = f"{base}-{i}"
        i += 1


def _articulo_marcar_error(art_id, mensaje):
    try:
        conn = get_db_connection()
        try:
            _art_sql(conn, "UPDATE articulos SET estado = 'error', error_msg = %s WHERE id = %s",
                     (str(mensaje)[:500], art_id))
            conn.commit()
        finally:
            conn.close()
    except Exception as e:
        print(f"❌ Artículos: no se pudo marcar el error de {art_id}: {e}")


def _trabajo_borradores(ids, tema_manual, avisar_a, panel_url):
    """Corre en segundo plano: elige temas, pide los borradores a Claude y los guarda como 'borrador'."""
    try:
        preguntas = _preguntas_pacientes_sofia()
    except Exception as e:
        print(f"⚠️ Artículos: no se pudieron leer las preguntas de Sofía: {e}")
        preguntas = ''
    try:
        conn = get_db_connection()
        try:
            existentes = _articulos_titulos_existentes(conn)
        finally:
            conn.close()
    except Exception as e:
        print(f"⚠️ Artículos: no se pudieron leer los existentes: {e}")
        existentes = list(articulos_ia.PAGINAS_EXISTENTES)

    if tema_manual:
        temas = [{'tema': tema_manual, 'motivo': 'Pedido desde el panel'}]
    else:
        temas = []
        try:
            temas = articulos_ia.proponer_temas(preguntas, existentes, cantidad=len(ids))
        except Exception as e:
            print(f"⚠️ Artículos: no se pudieron proponer temas: {e}")
        usados = {t.lower() for t in existentes} | {t['tema'].lower() for t in temas}
        for t in articulos_ia.TEMAS_BASE:  # completar con temas de reserva
            if len(temas) >= len(ids):
                break
            if t.lower() not in usados:
                temas.append({'tema': t, 'motivo': 'Duda frecuente en consulta'})
                usados.add(t.lower())

    hechos = []
    for i, art_id in enumerate(ids):
        if i >= len(temas):
            _articulo_marcar_error(art_id, 'No se encontró un tema nuevo para escribir.')
            continue
        tema = temas[i]['tema']
        try:
            a = articulos_ia.escribir_articulo(tema, preguntas, existentes)
            conn = get_db_connection()
            try:
                slug = _slug_disponible(conn, a['slug'], art_id)
                _art_sql(conn, '''UPDATE articulos SET slug = %s, tema = %s, titulo = %s, meta_descripcion = %s,
                        resumen = %s, cuerpo = %s, preguntas = %s, puntos_revisar = %s,
                        estado = 'borrador', error_msg = NULL
                    WHERE id = %s AND estado = 'generando' ''',
                         (slug, tema[:255], a['titulo'], a['meta_descripcion'], a['resumen'], a['cuerpo'],
                          json.dumps(a['preguntas'], ensure_ascii=False),
                          json.dumps(a['puntos_a_revisar'], ensure_ascii=False), art_id))
                conn.commit()
            finally:
                conn.close()
            existentes.append(a['titulo'])
            hechos.append(a['titulo'])
            print(f"✅ Artículos: borrador listo ({art_id}) {a['titulo']}")
        except Exception as e:
            print(f"❌ Artículos: falló el borrador {art_id} ({tema}): {e}")
            _articulo_marcar_error(art_id, f"No se pudo escribir: {e}")

    if avisar_a and hechos:
        lista = ''.join(f"<li>{escape(t)}</li>" for t in hechos)
        cuerpo = (f"<p>Claude dejó listo(s) <strong>{len(hechos)}</strong> borrador(es) de artículo para la web, "
                  f"a partir de lo que preguntan las pacientes:</p><ul>{lista}</ul>"
                  "<p><strong>Nada se publica hasta que lo apruebes.</strong> Revisa que la información médica "
                  "sea correcta, corrige lo que haga falta y pulsa «Aprobar y publicar».</p>")
        if panel_url:
            cuerpo += f"<p><a href='{escape(panel_url)}' style='color:#8B5A6B;font-weight:bold;'>Revisar artículos</a></p>"
        try:
            with app.app_context():
                send_email_api(to_email=avisar_a,
                               subject=f"{len(hechos)} artículo(s) nuevo(s) para revisar",
                               html_content=_envoltura_email('Artículos por revisar', cuerpo))
        except Exception as e:
            print(f"⚠️ Artículos: no se pudo avisar por correo: {e}")


def _iniciar_borradores(cantidad=1, tema=None, origen='automatico', avisar_a=None, panel_url=None):
    """Crea las filas 'generando' y lanza la escritura en segundo plano. Devuelve (ids, error)."""
    if not articulos_ia.disponible():
        return [], 'La conexión con Claude no está configurada (falta ANTHROPIC_API_KEY o la librería anthropic).'
    conn = get_db_connection()
    try:
        # Lo que quedó a medias por un reinicio del servidor pasa a 'error'
        _art_sql(conn, '''UPDATE articulos SET estado = 'error', error_msg = %s
                          WHERE estado = 'generando' AND created_at < NOW() - INTERVAL 20 MINUTE''',
                 ('Se interrumpió (posible reinicio del servidor). Puedes eliminarlo y generar otro.',))
        conn.commit()
        if _art_sql(conn, "SELECT 1 FROM articulos WHERE estado = 'generando' LIMIT 1").fetchone():
            return [], 'Ya se está escribiendo un artículo. Espera a que termine (1 a 3 minutos) y recarga.'
        ids = []
        for _ in range(max(1, int(cantidad))):
            cur = _art_sql(conn, '''INSERT INTO articulos (slug, tema, estado, origen, modelo)
                                    VALUES (%s, %s, 'generando', %s, %s)''',
                           (f"generando-{secrets.token_hex(6)}", (tema or None), origen, articulos_ia.MODEL))
            ids.append(cur.lastrowid)
        conn.commit()
    finally:
        conn.close()
    threading.Thread(target=_trabajo_borradores, args=(ids, tema, avisar_a, panel_url), daemon=True).start()
    return ids, None


@app.route('/cron/articulos-borradores', methods=['GET', 'POST'])
def cron_articulos_borradores():
    """Cron semanal: hasta 2 borradores nuevos (si no hay ya 4 sin revisar). ?dry_run=1 = solo contar."""
    error = _cron_autorizado()
    if error:
        return error
    conn = get_db_connection()
    try:
        fila = _art_sql(conn, "SELECT COUNT(*) AS n FROM articulos WHERE estado = 'borrador'").fetchone()
    finally:
        conn.close()
    pendientes = int((fila or {}).get('n') or 0)
    cantidad = min(2, ARTICULOS_MAX_PENDIENTES - pendientes)
    if str(request.args.get('dry_run', '0')).lower() in ('1', 'true', 'yes'):
        return jsonify({'ok': True, 'dry_run': True, 'borradores_sin_revisar': pendientes,
                        'se_generarian': max(0, cantidad)})
    if cantidad <= 0:
        return jsonify({'ok': True, 'omitido': f'ya hay {pendientes} borradores sin revisar'})
    ids, err = _iniciar_borradores(cantidad, avisar_a=EMAIL_DESTINATARIO,
                                   panel_url=f"{_canonical_base_url()}{url_for('admin_articulos')}")
    if err:
        return jsonify({'ok': False, 'error': err}), 409
    return jsonify({'ok': True, 'iniciados': len(ids),
                    'nota': 'Se escriben en segundo plano; llegará un correo cuando estén listos.'}), 202


@app.route('/admin/probar-correo', methods=['GET', 'POST'])
@login_required
def admin_probar_correo():
    """Envía un correo de prueba y muestra la respuesta exacta del proveedor (Resend/SendGrid)."""
    resultado = None
    destino = ''
    if request.method == 'POST':
        destino = (request.form.get('email') or '').strip().lower()[:200]
        if not validate_email(destino):
            flash('Escribe un correo válido.', 'warning')
        else:
            cuerpo = ("<p>Este es un <strong>correo de prueba</strong> de la web del consultorio.</p>"
                      "<p>Si lo recibiste, los correos a pacientes (confirmación de cita, recordatorios) "
                      "están funcionando.</p>")
            ok = send_email_api(to_email=destino,
                                subject='Prueba de correo — Consultorio Dra. Shirley Ramírez',
                                html_content=_envoltura_email('Prueba de correo', cuerpo),
                                reply_to=EMAIL_FROM)
            resultado = {
                'ok': bool(ok),
                'detalle': _ULTIMO_ENVIO_EMAIL.get('detalle') or ('' if ok else 'Sin detalle (revisa los logs).'),
            }

    # Últimos envíos y, si se pide, su estado de entrega real en Resend
    envios, estado = [], None
    try:
        _preparar_tablas_nuevas()
        conn = get_db_connection()
        try:
            cur = conn.cursor()
            cur.execute('''SELECT id, destino, asunto, ok, proveedor_id, detalle, created_at
                           FROM email_envios ORDER BY id DESC LIMIT 40''')
            envios = cur.fetchall() or []
        finally:
            conn.close()
    except Exception as e:
        print(f"⚠️ No se pudieron leer los envíos: {e}")
    consultar = (request.args.get('consultar') or '').strip()
    if consultar and re.fullmatch(r'[A-Za-z0-9-]{8,120}', consultar) and RESEND_AVAILABLE and RESEND_API_KEY:
        traduccion = {
            'delivered': 'ENTREGADO en el servidor de la paciente (si no lo ve, está en Spam/Promociones)',
            'bounced': 'REBOTADO: el correo no existe o el servidor lo rechazó',
            'complained': 'La persona lo marcó como spam',
            'delivery_delayed': 'Entrega retrasada: el servidor de la paciente aún no lo acepta',
            'sent': 'Enviado por Resend, esperando confirmación de entrega',
            'opened': 'ENTREGADO y abierto',
            'clicked': 'ENTREGADO, abierto y con clic',
            'queued': 'En cola',
            'scheduled': 'Programado',
            'failed': 'FALLÓ el envío',
            'suppressed': 'BLOQUEADO por Resend: ese correo rebotó o se quejó antes (lista de supresión)',
        }
        try:
            resend.api_key = RESEND_API_KEY
            r = resend.Emails.get(consultar)
            ev = (r.get('last_event') if isinstance(r, dict) else getattr(r, 'last_event', None)) or 'desconocido'
            para = r.get('to') if isinstance(r, dict) else getattr(r, 'to', '')
            estado = {'id': consultar, 'evento': ev, 'texto': traduccion.get(str(ev).lower(), str(ev)),
                      'para': ', '.join(para) if isinstance(para, list) else (para or '')}
        except Exception as e:
            estado = {'id': consultar, 'evento': 'error', 'texto': f'No se pudo consultar: {type(e).__name__}: {e}', 'para': ''}
    return render_template('admin_probar_correo.html', resultado=resultado, destino=destino,
                           proveedor=(EMAIL_PROVIDER or 'ninguno'), remitente=EMAIL_FROM,
                           configurado=EMAIL_CONFIGURED, envios=envios, estado=estado)


@app.route('/admin/articulos')
@login_required
def admin_articulos():
    conn = get_db_connection()
    try:
        filas = _art_sql(conn, '''SELECT id, slug, tema, titulo, estado, origen, error_msg,
                                         created_at, updated_at, published_at
                                  FROM articulos
                                  ORDER BY FIELD(estado, 'generando', 'borrador', 'error', 'publicado', 'descartado'),
                                           updated_at DESC
                                  LIMIT 300''').fetchall() or []
    finally:
        conn.close()
    grupos = {}
    for f in filas:
        grupos.setdefault(f['estado'], []).append(f)
    return render_template('admin_articulos.html', grupos=grupos, ia_disponible=articulos_ia.disponible(),
                           max_pendientes=ARTICULOS_MAX_PENDIENTES)


@app.route('/admin/articulos/generar', methods=['POST'])
@login_required
def admin_articulos_generar():
    tema = re.sub(r'\s+', ' ', request.form.get('tema') or '').strip()[:200]
    ids, err = _iniciar_borradores(1, tema or None, origen='manual')
    if err:
        flash(err, 'warning')
    else:
        flash('Claude está escribiendo el borrador. Tarda de 1 a 3 minutos: recarga esta página para verlo.', 'success')
    return redirect(url_for('admin_articulos'))


def _preguntas_desde_texto(texto):
    """Bloques separados por línea en blanco: 1.ª línea = pregunta, resto = respuesta."""
    preguntas = []
    for bloque in re.split(r'\n\s*\n', (texto or '').replace('\r\n', '\n')):
        lineas = [l.strip() for l in bloque.strip().split('\n') if l.strip()]
        if len(lineas) >= 2:
            preguntas.append({'pregunta': lineas[0][:300], 'respuesta': ' '.join(lineas[1:])[:1500]})
    return preguntas[:8]


@app.route('/admin/articulos/<int:art_id>', methods=['GET', 'POST'])
@login_required
def admin_articulo_editar(art_id):
    conn = get_db_connection()
    try:
        a = _articulo_desde_fila(_art_sql(conn, "SELECT * FROM articulos WHERE id = %s", (art_id,)).fetchone())
        if not a:
            flash('Ese artículo no existe.', 'warning')
            return redirect(url_for('admin_articulos'))

        if request.method == 'POST':
            accion = request.form.get('accion') or ''
            if a['estado'] == 'generando':
                flash('Este artículo todavía se está escribiendo. Espera y recarga.', 'warning')
                return redirect(url_for('admin_articulo_editar', art_id=art_id))

            if accion in ('guardar', 'publicar'):
                titulo = re.sub(r'\s+', ' ', request.form.get('titulo') or '').strip()[:200]
                meta = re.sub(r'\s+', ' ', request.form.get('meta_descripcion') or '').strip()[:300]
                resumen = (request.form.get('resumen') or '').strip()[:1500]
                cuerpo = (request.form.get('cuerpo') or '').replace('\r\n', '\n').strip()[:30000]
                preguntas = _preguntas_desde_texto(request.form.get('preguntas') or '')
                if not titulo or not cuerpo:
                    flash('El título y el texto del artículo no pueden quedar vacíos.', 'warning')
                    return redirect(url_for('admin_articulo_editar', art_id=art_id))
                slug = a['slug']
                if a['estado'] != 'publicado':  # la dirección no cambia una vez publicada (Google ya la conoce)
                    slug = _slug_disponible(conn, request.form.get('slug') or titulo, art_id)
                estado = a['estado'] if a['estado'] in ('borrador', 'publicado') else 'borrador'
                if accion == 'publicar':
                    if request.form.get('revisado') != '1':
                        flash('Para publicar, marca la casilla confirmando que revisaste el contenido médico.', 'warning')
                        return redirect(url_for('admin_articulo_editar', art_id=art_id))
                    estado = 'publicado'
                _art_sql(conn, '''UPDATE articulos SET titulo = %s, slug = %s, meta_descripcion = %s, resumen = %s,
                                  cuerpo = %s, preguntas = %s, estado = %s, error_msg = NULL,
                                  published_at = CASE WHEN %s = 'publicado' THEN COALESCE(published_at, NOW())
                                                      ELSE published_at END
                                  WHERE id = %s''',
                         (titulo, slug, meta, resumen, cuerpo, json.dumps(preguntas, ensure_ascii=False),
                          estado, estado, art_id))
                conn.commit()
                _ARTICULOS_CACHE['t'] = 0.0
                if accion == 'publicar':
                    flash('¡Publicado! Ya está en la web y en el mapa del sitio para Google.', 'success')
                else:
                    flash('Cambios guardados.', 'success')
                return redirect(url_for('admin_articulo_editar', art_id=art_id))

            nuevos = {'despublicar': 'borrador', 'descartar': 'descartado', 'restaurar': 'borrador'}
            if accion in nuevos:
                if accion == 'restaurar' and not (a.get('cuerpo') or '').strip():
                    flash('Este artículo no tiene texto que restaurar.', 'warning')
                else:
                    _art_sql(conn, "UPDATE articulos SET estado = %s WHERE id = %s", (nuevos[accion], art_id))
                    conn.commit()
                    _ARTICULOS_CACHE['t'] = 0.0
                    flash({'despublicar': 'Quitado de la web. Queda como borrador.',
                           'descartar': 'Artículo descartado.',
                           'restaurar': 'Artículo devuelto a borradores.'}[accion], 'success')
                return redirect(url_for('admin_articulo_editar', art_id=art_id))

            if accion == 'eliminar' and a['estado'] in ('descartado', 'error'):
                _art_sql(conn, "DELETE FROM articulos WHERE id = %s", (art_id,))
                conn.commit()
                flash('Artículo eliminado definitivamente.', 'success')
                return redirect(url_for('admin_articulos'))

            flash('Acción no válida.', 'warning')
            return redirect(url_for('admin_articulo_editar', art_id=art_id))
    finally:
        conn.close()

    preguntas_texto = '\n\n'.join(f"{p.get('pregunta', '')}\n{p.get('respuesta', '')}" for p in a['preguntas'])
    return render_template('admin_articulo_editar.html', a=a, preguntas_texto=preguntas_texto,
                           url_publica=url_for('articulo_detalle', slug=a['slug']))


@app.route('/admin/articulos/<int:art_id>/vista-previa')
@login_required
def admin_articulo_vista_previa(art_id):
    conn = get_db_connection()
    try:
        a = _articulo_desde_fila(_art_sql(conn, "SELECT * FROM articulos WHERE id = %s", (art_id,)).fetchone())
    finally:
        conn.close()
    if not a or not (a.get('cuerpo') or '').strip():
        flash('Este artículo todavía no tiene texto para mostrar.', 'warning')
        return redirect(url_for('admin_articulos'))
    return _render_articulo(a, vista_previa=True)


def _render_articulo(a, vista_previa=False):
    return render_template(
        'articulo.html', a=a, vista_previa=vista_previa,
        cuerpo_html=articulos_ia.cuerpo_a_html(a.get('cuerpo')),
        resumen_html=articulos_ia.cuerpo_a_html(a.get('resumen')),
        resumen_plano=articulos_ia.texto_plano_resumen(a.get('resumen') or a.get('meta_descripcion')),
        preguntas=[{'pregunta': articulos_ia.texto_plano_resumen(p.get('pregunta')),
                    'respuesta': articulos_ia.texto_plano_resumen(p.get('respuesta'))} for p in a.get('preguntas') or []],
        # Los artículos solo existen en español: en /en/... o /ht/... la canónica apunta a la versión en español
        url_canonica=f"{_canonical_base_url()}{_ruta_sin_idioma('articulo_detalle', slug=a['slug'])}",
        base_url=_canonical_base_url(),
    )


def _articulos_publicados():
    conn = get_db_connection()
    try:
        return _art_sql(conn, '''SELECT slug, titulo, meta_descripcion, published_at, updated_at FROM articulos
                                 WHERE estado = 'publicado' ORDER BY published_at DESC LIMIT 500''').fetchall() or []
    finally:
        conn.close()


# ==================== PAGO DE CONSULTAS DESDE EL EXTRANJERO (PayPal.Me) ====================
# No hay integración con la API de PayPal: el sitio solo lleva al familiar al enlace PayPal.Me
# con el importe. El pago NUNCA se da por hecho: el consultorio lo verifica a mano en PayPal.

_RE_NOMBRE_PAGO = re.compile(r"^[A-Za-zÀ-ÖØ-öø-ÿÑñ' .-]{3,80}$")


def _telefono_rd(valor):
    """Normaliza un teléfono de RD (809/829/849 + 7 dígitos). Devuelve '' si no es válido."""
    digitos = re.sub(r'\D', '', valor or '')
    if len(digitos) == 11 and digitos.startswith('1'):
        digitos = digitos[1:]
    if len(digitos) == 10 and digitos[:3] in ('809', '829', '849'):
        return f"({digitos[:3]}) {digitos[3:6]}-{digitos[6:]}"
    return ''


def _telefono_internacional(valor):
    """Teléfono opcional de quien paga (cualquier país). Devuelve (texto_limpio, ok)."""
    valor = ' '.join((valor or '').split())[:25]
    if not valor:
        return '', True
    digitos = re.sub(r'\D', '', valor)
    if re.search(r'[^\d+\s().-]', valor) or not 7 <= len(digitos) <= 15:
        return valor, False
    return valor, True


def _guardar_pago_consulta(opcion, paciente, telefono, pagador, pagador_telefono, client_ip):
    """Guarda la intención de pago (estado 'pendiente_verificacion'). Devuelve el id o None."""
    conn = get_db_connection()
    try:
        conn.execute('''
            CREATE TABLE IF NOT EXISTS pagos_consulta (
                id INT AUTO_INCREMENT PRIMARY KEY,
                tipo VARCHAR(20) NOT NULL,
                monto_usd DECIMAL(8,2) NOT NULL,
                paciente VARCHAR(80) NOT NULL,
                telefono VARCHAR(20) NOT NULL,
                pagador VARCHAR(80),
                pagador_telefono VARCHAR(25),
                estado VARCHAR(30) NOT NULL DEFAULT 'pendiente_verificacion',
                ip VARCHAR(64),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_pagos_consulta_fecha (created_at)
            )
        ''')
        # La tabla pudo crearse antes de existir esta columna
        if not conn.execute("SHOW COLUMNS FROM pagos_consulta LIKE 'pagador_telefono'").fetchone():
            conn.execute("ALTER TABLE pagos_consulta ADD COLUMN pagador_telefono VARCHAR(25) NULL AFTER pagador")
        cur = conn.execute(
            '''INSERT INTO pagos_consulta (tipo, monto_usd, paciente, telefono, pagador, pagador_telefono, ip)
               VALUES (%s, %s, %s, %s, %s, %s, %s)''',
            (opcion, PAGO_CONSULTA_OPCIONES[opcion]['monto'], paciente, telefono, pagador or None,
             pagador_telefono or None, client_ip[:64]),
        )
        nuevo_id = cur.lastrowid
        conn.commit()
        return nuevo_id
    finally:
        conn.close()


def _avisar_pago_consulta(ref, opcion, paciente, telefono, pagador, pagador_telefono='', lang='es', con_api=False):
    """Aviso a la doctora: alguien va camino de PayPal. NO es una confirmación de pago."""
    from markupsafe import escape
    o = PAGO_CONSULTA_OPCIONES[opcion]
    idioma = {'ht': 'Kreyòl (página en creole haitiano)', 'en': 'Inglés'}.get(lang, 'Español')
    if con_api:
        nota = (f'<strong>Importante:</strong> esto NO confirma el pago. Si la persona completa el pago, te llegará '
                f'otro correo <strong>"✅ Pago confirmado {ref}"</strong>. En PayPal la referencia aparece como '
                f'<strong>número de factura</strong>.')
    else:
        nota = (f'<strong>Importante:</strong> esto NO confirma el pago. Revisa en PayPal que llegó un pago de '
                f'<strong>US${o["monto"]}</strong> con la referencia <strong>{ref}</strong> antes de darlo por pagado.')
    html = f"""
    <div style="font-family:Arial,sans-serif;max-width:560px;color:#333">
      <h2 style="color:#6B3A4B;margin:0 0 6px">Pago de consulta iniciado (sin confirmar)</h2>
      <p style="margin:0 0 16px;color:#8a2c2c">{nota}</p>
      <table style="border-collapse:collapse;width:100%">
        <tr><td style="padding:6px 0;color:#777">Referencia</td><td><strong>{ref}</strong></td></tr>
        <tr><td style="padding:6px 0;color:#777">Tipo</td><td>{escape(o['titulo'])} — US${o['monto']}</td></tr>
        <tr><td style="padding:6px 0;color:#777">Paciente</td><td>{escape(paciente)}</td></tr>
        <tr><td style="padding:6px 0;color:#777">Teléfono (RD)</td><td>{escape(telefono)}</td></tr>
        <tr><td style="padding:6px 0;color:#777">Quien paga</td><td>{escape(pagador) if pagador else 'No indicado'}</td></tr>
        <tr><td style="padding:6px 0;color:#777">Teléfono de quien paga</td><td>{escape(pagador_telefono) if pagador_telefono else 'No indicado'}</td></tr>
        <tr><td style="padding:6px 0;color:#777">Idioma</td><td>{idioma}</td></tr>
      </table>
    </div>"""
    etiqueta = {'ht': ' [Kreyòl]', 'en': ' [English]'}.get(lang, '')
    return send_email_api(to_email=EMAIL_DESTINATARIO,
                          subject=f'Pago de consulta iniciado {ref}{etiqueta} — {paciente} (verificar en PayPal)',
                          html_content=html)


# ---------- PayPal Orders v2 (botones con referencia y confirmación automática) ----------

_paypal_token_cache = {'token': None, 'expira': 0.0}


def _paypal_botones_activos():
    """Botones con API: en live para todos; en sandbox solo para usuarios del panel (pruebas)."""
    if not PAYPAL_API_OK:
        return False
    if PAYPAL_MODE == 'live':
        return True
    try:
        return bool(current_user.is_authenticated)
    except Exception:
        return False


def _paypal_access_token():
    """Token OAuth de PayPal, guardado en memoria hasta poco antes de vencer."""
    import requests
    ahora = time.time()
    if _paypal_token_cache['token'] and ahora < _paypal_token_cache['expira']:
        return _paypal_token_cache['token']
    r = requests.post(f'{PAYPAL_API_BASE}/v1/oauth2/token', data={'grant_type': 'client_credentials'},
                      auth=(PAYPAL_CLIENT_ID, PAYPAL_CLIENT_SECRET), timeout=15)
    r.raise_for_status()
    data = r.json()
    _paypal_token_cache['token'] = data['access_token']
    _paypal_token_cache['expira'] = ahora + max(60, int(data.get('expires_in') or 0) - 120)
    return _paypal_token_cache['token']


def _paypal_api(method, path, payload=None, request_id=None):
    """Llama a la API REST de PayPal. Devuelve (status_code, json)."""
    import requests
    headers = {'Authorization': f'Bearer {_paypal_access_token()}', 'Content-Type': 'application/json'}
    if request_id:
        headers['PayPal-Request-Id'] = request_id  # evita órdenes/capturas duplicadas si se reintenta
    r = requests.request(method, f'{PAYPAL_API_BASE}{path}', json=payload, headers=headers, timeout=20)
    try:
        cuerpo = r.json()
    except ValueError:
        cuerpo = {}
    return r.status_code, cuerpo


def _pagos_consulta_columnas_paypal(conn):
    """Columnas para guardar la confirmación de PayPal (la tabla pudo crearse antes)."""
    nuevas = {
        'paypal_order_id': 'VARCHAR(40) NULL',
        'paypal_capture_id': 'VARCHAR(40) NULL',
        'paypal_email': 'VARCHAR(120) NULL',
        'paypal_nombre': 'VARCHAR(120) NULL',
        'paypal_modo': 'VARCHAR(10) NULL',
        'pagado_at': 'TIMESTAMP NULL',
    }
    for col, tipo in nuevas.items():
        if not conn.execute(f"SHOW COLUMNS FROM pagos_consulta LIKE '{col}'").fetchone():
            conn.execute(f'ALTER TABLE pagos_consulta ADD COLUMN {col} {tipo}')


def _avisar_pago_confirmado(ref, pago, captura_id, monto, payer_nombre, payer_email, estado='pagado'):
    """Aviso a la doctora: PayPal confirmó el cobro (o lo dejó en revisión)."""
    from markupsafe import escape
    o = PAGO_CONSULTA_OPCIONES.get(pago.get('tipo')) or {'titulo': pago.get('titulo') or pago.get('tipo') or 'Consulta'}
    prueba = PAYPAL_MODE != 'live'
    aviso_prueba = ('<p style="margin:0 0 14px;padding:8px 12px;background:#fff3cd;border-radius:8px;color:#7a5b00">'
                    '<strong>PRUEBA (sandbox):</strong> este pago no es dinero real.</p>') if prueba else ''
    if estado == 'pagado':
        titulo = '✅ Pago confirmado por PayPal'
        texto = (f'PayPal confirmó el cobro de <strong>US${escape(monto)}</strong> para la referencia '
                 f'<strong>{ref}</strong>. Ya puedes contactar al paciente para coordinar la cita.')
    else:
        titulo = '⏳ Pago en revisión en PayPal'
        texto = (f'PayPal recibió el pago de <strong>US${escape(monto)}</strong> para la referencia <strong>{ref}</strong>, '
                 f'pero lo dejó en revisión o el monto no coincide. Revísalo en PayPal antes de darlo por pagado.')
    html = f"""
    <div style="font-family:Arial,sans-serif;max-width:560px;color:#333">
      {aviso_prueba}
      <h2 style="color:#1e7a46;margin:0 0 6px">{titulo}</h2>
      <p style="margin:0 0 16px">{texto}</p>
      <table style="border-collapse:collapse;width:100%">
        <tr><td style="padding:6px 0;color:#777">Referencia (n.º de factura en PayPal)</td><td><strong>{ref}</strong></td></tr>
        <tr><td style="padding:6px 0;color:#777">ID de transacción PayPal</td><td><strong>{escape(captura_id)}</strong></td></tr>
        <tr><td style="padding:6px 0;color:#777">Tipo</td><td>{escape(o['titulo'])}</td></tr>
        <tr><td style="padding:6px 0;color:#777">Paciente</td><td>{escape(pago.get('paciente') or '')}</td></tr>
        <tr><td style="padding:6px 0;color:#777">Teléfono (RD)</td><td>{escape(pago.get('telefono') or '')}</td></tr>
        <tr><td style="padding:6px 0;color:#777">Pagó en PayPal</td><td>{escape(payer_nombre or 'No indicado')}</td></tr>
        <tr><td style="padding:6px 0;color:#777">Correo PayPal de quien pagó</td><td>{escape(payer_email or 'No indicado')}</td></tr>
        <tr><td style="padding:6px 0;color:#777">Teléfono de quien paga</td><td>{escape(pago.get('pagador_telefono') or 'No indicado')}</td></tr>
      </table>
    </div>"""
    etiqueta = ' [PRUEBA]' if prueba else ''
    asunto = '✅ Pago confirmado' if estado == 'pagado' else '⏳ Pago en revisión'
    return send_email_api(to_email=EMAIL_DESTINATARIO,
                          subject=f"{asunto} {ref}{etiqueta} — {pago.get('paciente') or ''} (US${monto})",
                          html_content=html)


def _paypal_crear_orden(ref, custom_id, titulo, paciente, monto):
    """Crea una orden en PayPal (la referencia va como n.º de factura). Devuelve el id de la orden o None."""
    paciente = (paciente or '')[:60]
    payload = {
        'intent': 'CAPTURE',
        'purchase_units': [{
            'reference_id': ref,
            'invoice_id': ref,
            'custom_id': str(custom_id or ''),
            'description': f"{titulo} - Paciente: {paciente}"[:127],
            'soft_descriptor': 'DRA RAMIREZ',
            'amount': {
                'currency_code': 'USD',
                'value': monto,
                'breakdown': {'item_total': {'currency_code': 'USD', 'value': monto}},
            },
            'items': [{
                'name': f"{titulo} ({ref})"[:127],
                'sku': ref,
                'quantity': '1',
                'category': 'DIGITAL_GOODS',
                'unit_amount': {'currency_code': 'USD', 'value': monto},
            }],
        }],
        # application_context (y no payment_source.paypal) para que funcione igual con el botón de tarjeta
        'application_context': {
            'brand_name': 'Dra. Shirley Ramirez',
            'shipping_preference': 'NO_SHIPPING',
            'user_action': 'PAY_NOW',
        },
    }
    try:
        status, data = _paypal_api('POST', '/v2/checkout/orders', payload)
    except Exception as e:
        print(f"⚠️ PayPal crear orden {ref}: {type(e).__name__}: {e}")
        return None
    if status not in (200, 201) or not data.get('id'):
        print(f"⚠️ PayPal crear orden {ref}: HTTP {status} {str(data)[:400]}")
        return None
    return data['id']


def _paypal_capturar_orden(order_id, ref, monto_esperado):
    """Captura una orden aprobada. Devuelve un dict con 'error' o con el resultado del cobro."""
    try:
        status, data = _paypal_api('POST', f'/v2/checkout/orders/{order_id}/capture', {},
                                   request_id=f'cap-{order_id}')
    except Exception as e:
        print(f"⚠️ PayPal capturar {ref}: {type(e).__name__}: {e}")
        return {'error': 'paypal'}
    detalle = ((data.get('details') or [{}])[0] or {}).get('issue') if isinstance(data, dict) else None
    if detalle == 'INSTRUMENT_DECLINED':
        return {'error': 'rechazado'}   # el comprador puede intentar con otro método
    if status not in (200, 201):
        print(f"⚠️ PayPal capturar {ref}: HTTP {status} {str(data)[:400]}")
        return {'error': 'paypal'}
    try:
        captura = data['purchase_units'][0]['payments']['captures'][0]
    except (KeyError, IndexError, TypeError):
        captura = {}
    estado_captura = (captura.get('status') or '').upper()
    monto = (captura.get('amount') or {}).get('value') or ''
    payer = data.get('payer') or {}
    nombre = payer.get('name') or {}
    if estado_captura == 'COMPLETED' and monto == monto_esperado:
        estado = 'pagado'
    elif estado_captura in ('COMPLETED', 'PENDING'):
        estado = 'pendiente_revision'   # monto distinto o PayPal lo dejó en revisión
    else:
        print(f"⚠️ PayPal capturar {ref}: estado {estado_captura}")
        return {'error': 'no_completado'}
    return {
        'estado': estado,
        'capture_id': captura.get('id') or '',
        'monto': monto,
        'payer_nombre': ' '.join(x for x in [nombre.get('given_name'), nombre.get('surname')] if x),
        'payer_email': payer.get('email_address') or '',
    }


@app.route('/pagar-consulta/paypal/orden', methods=['POST'])
@rate_limit(max_requests=10, window=60)
def pago_paypal_crear_orden():
    """Crea la orden en PayPal con el monto y la referencia guardados en la sesión (nunca del navegador)."""
    if not _paypal_botones_activos():
        return jsonify({'error': 'no_disponible'}), 403
    pend = session.get('pago_paypal') or {}
    opcion = pend.get('opcion')
    if opcion not in PAGO_CONSULTA_OPCIONES or not pend.get('ref'):
        return jsonify({'error': 'sin_pago'}), 400
    o = PAGO_CONSULTA_OPCIONES[opcion]
    ref = pend['ref']
    order_id = _paypal_crear_orden(ref, pend.get('id'), o['titulo'], pend.get('paciente'), o['monto'])
    if not order_id:
        return jsonify({'error': 'paypal'}), 502
    data = {'id': order_id}
    pend['order_id'] = data['id']
    session['pago_paypal'] = pend
    if pend.get('id'):
        try:
            conn = get_db_connection()
            try:
                _pagos_consulta_columnas_paypal(conn)
                conn.execute('UPDATE pagos_consulta SET paypal_order_id = %s, paypal_modo = %s WHERE id = %s',
                             (data['id'], PAYPAL_MODE, pend['id']))
                conn.commit()
            finally:
                conn.close()
        except Exception as e:
            print(f"⚠️ PayPal {ref}: no se guardó la orden: {e}")
    return jsonify({'id': data['id']})


@app.route('/pagar-consulta/paypal/capturar', methods=['POST'])
@rate_limit(max_requests=10, window=60)
def pago_paypal_capturar():
    """Captura la orden aprobada. Solo aquí el pago queda confirmado."""
    if not _paypal_botones_activos():
        return jsonify({'error': 'no_disponible'}), 403
    pend = session.get('pago_paypal') or {}
    order_id = ((request.get_json(silent=True) or {}).get('orderID') or '').strip()
    if not order_id or order_id != pend.get('order_id'):
        return jsonify({'error': 'orden_invalida'}), 400
    ref = pend.get('ref') or ''
    esperado = (PAGO_CONSULTA_OPCIONES.get(pend.get('opcion')) or {}).get('monto')
    res = _paypal_capturar_orden(order_id, ref, esperado)
    if res.get('error') == 'rechazado':
        return jsonify({'error': 'rechazado', 'reintentar': True}), 422
    if res.get('error'):
        return jsonify({'error': res['error']}), 502 if res['error'] == 'paypal' else 422
    nuevo_estado = res['estado']

    pago = {'tipo': pend.get('opcion'), 'paciente': pend.get('paciente'), 'telefono': pend.get('telefono'),
            'pagador_telefono': pend.get('pagador_telefono')}
    if pend.get('id'):
        try:
            conn = get_db_connection()
            try:
                _pagos_consulta_columnas_paypal(conn)
                conn.execute('''UPDATE pagos_consulta
                                SET estado = %s, paypal_capture_id = %s, paypal_email = %s, paypal_nombre = %s,
                                    paypal_modo = %s, pagado_at = CASE WHEN %s = 'pagado' THEN NOW() ELSE pagado_at END
                                WHERE id = %s''',
                             (nuevo_estado, res['capture_id'], res['payer_email'][:120] or None,
                              res['payer_nombre'][:120] or None, PAYPAL_MODE, nuevo_estado, pend['id']))
                conn.commit()
            finally:
                conn.close()
        except Exception as e:
            print(f"⚠️ PayPal {ref}: pago capturado pero no se guardó en la base de datos: {e}")

    try:
        _avisar_pago_confirmado(ref, pago, res['capture_id'], res['monto'], res['payer_nombre'],
                                res['payer_email'], estado=nuevo_estado)
    except Exception as e:
        print(f"⚠️ PayPal {ref}: no se pudo enviar el aviso de pago confirmado: {e}")
    session.pop('pago_paypal', None)
    return jsonify({'ok': True, 'estado': nuevo_estado, 'ref': ref, 'transaccion': res['capture_id']})


# ---------- Cobros personalizados (monto libre, creados desde el panel) ----------
# El panel crea un cobro (concepto + monto + paciente) y genera un enlace único /pagar/<token>
# para enviarlo por WhatsApp. Se paga con los mismos botones de PayPal; la referencia CP-XXXXX
# viaja como n.º de factura y al capturar llega el correo "✅ Pago confirmado".

_COBROS_TABLA_OK = False
_RE_TOKEN_COBRO = re.compile(r'^[A-Za-z0-9_-]{16,40}$')
COBRO_MONTO_MIN = 1
COBRO_MONTO_MAX = 10000
COBRO_ESTADOS = {
    'pendiente': 'Pendiente de pago',
    'pagado': 'Pagado',
    'pendiente_revision': 'En revisión (PayPal)',
    'anulado': 'Anulado',
}


def _cobros_tabla(conn):
    global _COBROS_TABLA_OK
    if _COBROS_TABLA_OK:
        return
    conn.execute('''
        CREATE TABLE IF NOT EXISTS cobros_personalizados (
            id INT AUTO_INCREMENT PRIMARY KEY,
            token VARCHAR(40) NOT NULL,
            concepto VARCHAR(120) NOT NULL,
            monto_usd DECIMAL(10,2) NOT NULL,
            paciente VARCHAR(80) NOT NULL,
            telefono VARCHAR(25) NULL,
            nota VARCHAR(255) NULL,
            estado VARCHAR(30) NOT NULL DEFAULT 'pendiente',
            creado_por VARCHAR(120) NULL,
            paypal_order_id VARCHAR(40) NULL,
            paypal_capture_id VARCHAR(40) NULL,
            paypal_email VARCHAR(120) NULL,
            paypal_nombre VARCHAR(120) NULL,
            paypal_modo VARCHAR(10) NULL,
            pagado_at TIMESTAMP NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE KEY uq_cobros_token (token),
            INDEX idx_cobros_fecha (created_at)
        )
    ''')
    # Columnas agregadas después de crear la tabla
    for col, tipo in {'email_pagador': 'VARCHAR(120) NULL', 'email_enviado_at': 'TIMESTAMP NULL'}.items():
        if not conn.execute(f"SHOW COLUMNS FROM cobros_personalizados LIKE '{col}'").fetchone():
            conn.execute(f'ALTER TABLE cobros_personalizados ADD COLUMN {col} {tipo}')
    conn.commit()
    _COBROS_TABLA_OK = True


def _enviar_email_cobro(cobro, email):
    """Envía al pagador el enlace de pago del cobro. Devuelve True si el proveedor de correo lo aceptó."""
    from markupsafe import escape
    ref = _ref_cobro(cobro['id'])
    monto = _monto_cobro_str(cobro['monto_usd'])
    link = _link_cobro(cobro['token'])
    nota = (f'<tr><td style="padding:8px 0;color:#7A646C">Nota</td>'
            f'<td style="padding:8px 0;text-align:right;color:#4A2C36">{escape(cobro["nota"])}</td></tr>') if cobro.get('nota') else ''
    html = f"""
    <div style="background:#F6E8EC;padding:28px 12px;font-family:Arial,Helvetica,sans-serif">
      <div style="max-width:520px;margin:0 auto;background:#fff;border-radius:18px;padding:30px 26px;color:#333">
        <p style="margin:0 0 4px;font-size:12px;letter-spacing:2px;text-transform:uppercase;color:#8B5A6B;font-weight:bold;text-align:center">Solicitud de pago</p>
        <h1 style="margin:0 0 4px;font-family:Georgia,serif;color:#4A2C36;font-size:24px;text-align:center">Dra. Shirley Ramírez</h1>
        <p style="margin:0 0 18px;color:#7A646C;text-align:center;font-size:14px">Ginecóloga · Santo Domingo</p>
        <p style="margin:0 0 6px;text-align:center;font-size:34px;font-weight:bold;color:#6B3A4B">US${monto}</p>
        <table style="width:100%;border-collapse:collapse;margin:14px 0 22px;font-size:14px">
          <tr><td style="padding:8px 0;color:#7A646C;border-bottom:1px solid #EFE1E6">Concepto</td>
              <td style="padding:8px 0;text-align:right;color:#4A2C36;font-weight:bold;border-bottom:1px solid #EFE1E6">{escape(cobro['concepto'])}</td></tr>
          <tr><td style="padding:8px 0;color:#7A646C;border-bottom:1px solid #EFE1E6">Paciente</td>
              <td style="padding:8px 0;text-align:right;color:#4A2C36;font-weight:bold;border-bottom:1px solid #EFE1E6">{escape(cobro['paciente'])}</td></tr>
          <tr><td style="padding:8px 0;color:#7A646C;border-bottom:1px solid #EFE1E6">Referencia</td>
              <td style="padding:8px 0;text-align:right;color:#4A2C36;font-weight:bold;border-bottom:1px solid #EFE1E6">{ref}</td></tr>
          {nota}
        </table>
        <p style="text-align:center;margin:0 0 18px">
          <a href="{escape(link)}" style="display:inline-block;background:#6B3A4B;color:#fff;text-decoration:none;font-weight:bold;padding:14px 34px;border-radius:999px;font-size:16px">Pagar ahora</a>
        </p>
        <p style="margin:0 0 6px;text-align:center;color:#7A646C;font-size:13px">Puedes pagar con PayPal o con tarjeta de crédito/débito.</p>
        <p style="margin:0 0 18px;text-align:center;color:#9A8A90;font-size:12px;word-break:break-all">Si el botón no funciona, copia este enlace:<br>{escape(link)}</p>
        <p style="margin:0;text-align:center;color:#7A646C;font-size:13px">¿Dudas? Escríbenos por WhatsApp o llama al {SITE_PHONE_DISPLAY}.</p>
      </div>
    </div>"""
    return bool(send_email_api(to_email=email,
                               subject=f'Solicitud de pago {ref} — US${monto} | Dra. Shirley Ramírez',
                               html_content=html, reply_to=EMAIL_DESTINATARIO))


def _cobro_enviar_y_marcar(conn, cobro, email):
    """Envía el correo del cobro y guarda a qué correo y cuándo se envió."""
    ok = _enviar_email_cobro(cobro, email)
    if ok:
        conn.execute('UPDATE cobros_personalizados SET email_pagador = %s, email_enviado_at = NOW() WHERE id = %s',
                     (email, cobro['id']))
    else:
        conn.execute('UPDATE cobros_personalizados SET email_pagador = %s WHERE id = %s', (email, cobro['id']))
    conn.commit()
    return ok


def _ref_cobro(cobro_id):
    return f'CP-{int(cobro_id):05d}'


def _monto_cobro_str(valor):
    """'75' / '75.5' / Decimal('75.50') -> '75.50' (formato que exige PayPal)."""
    from decimal import Decimal
    return f'{Decimal(str(valor)):.2f}'


def _parse_monto_cobro(texto):
    """Lee el monto escrito en el panel. Devuelve '75.00' o None si no es válido."""
    from decimal import Decimal, InvalidOperation
    limpio = (texto or '').replace('US$', '').replace('$', '').replace('USD', '').replace(' ', '').strip()
    if limpio.count(',') == 1 and '.' not in limpio:
        limpio = limpio.replace(',', '.')        # 75,50 -> 75.50
    else:
        limpio = limpio.replace(',', '')         # 1,250.00 -> 1250.00
    try:
        valor = Decimal(limpio)
    except (InvalidOperation, ValueError):
        return None
    if not valor.is_finite() or valor != valor.quantize(Decimal('0.01')):
        return None
    if not COBRO_MONTO_MIN <= valor <= COBRO_MONTO_MAX:
        return None
    return f'{valor:.2f}'


def _cobro_por_token(conn, token):
    if not _RE_TOKEN_COBRO.match(token or ''):
        return None
    return conn.execute('SELECT * FROM cobros_personalizados WHERE token = %s', (token,)).fetchone()


def _link_cobro(token):
    if PRODUCTION:
        return url_for('cobro_pagar', token=token, _external=True, _scheme='https')
    return url_for('cobro_pagar', token=token, _external=True)


@app.route('/admin/cobros', methods=['GET', 'POST'])
@login_required
def admin_cobros():
    """Crear cobros con monto libre y ver su estado."""
    conn = get_db_connection()
    try:
        _cobros_tabla(conn)
        errores, datos = {}, {}
        if request.method == 'POST':
            f = request.form
            datos = {
                'concepto': ' '.join((f.get('concepto') or '').split())[:120],
                'monto': (f.get('monto') or '').strip()[:20],
                'paciente': ' '.join((f.get('paciente') or '').split())[:80],
                'telefono': (f.get('telefono') or '').strip()[:25],
                'nota': ' '.join((f.get('nota') or '').split())[:255],
                'email': (f.get('email') or '').strip().lower()[:120],
            }
            monto = _parse_monto_cobro(datos['monto'])
            if datos['email'] and not validate_email(datos['email']):
                errores['email'] = 'El correo no parece válido. Corrígelo o déjalo vacío.'
            if len(datos['concepto']) < 3:
                errores['concepto'] = 'Escribe el concepto (por ejemplo: Colposcopia).'
            if not monto:
                errores['monto'] = f'Escribe un monto válido entre US${COBRO_MONTO_MIN} y US${COBRO_MONTO_MAX:,} (ej.: 75 o 75.50).'
            if len(datos['paciente']) < 3:
                errores['paciente'] = 'Escribe el nombre del paciente.'
            telefono = ''
            if datos['telefono']:
                telefono = _telefono_rd(datos['telefono'])
                if not telefono:
                    errores['telefono'] = 'Teléfono de RD no válido (809, 829 u 849 + 7 dígitos). Puedes dejarlo vacío.'
            if not errores:
                token = secrets.token_urlsafe(16)
                cur = conn.execute(
                    '''INSERT INTO cobros_personalizados (token, concepto, monto_usd, paciente, telefono, nota, creado_por)
                       VALUES (%s, %s, %s, %s, %s, %s, %s)''',
                    (token, datos['concepto'], monto, datos['paciente'], telefono or None,
                     datos['nota'] or None, (getattr(current_user, 'email', '') or '')[:120] or None),
                )
                conn.commit()
                nuevo_id = cur.lastrowid
                ref = _ref_cobro(nuevo_id)
                if datos['email']:
                    nuevo = conn.execute('SELECT * FROM cobros_personalizados WHERE id = %s', (nuevo_id,)).fetchone()
                    try:
                        enviado = _cobro_enviar_y_marcar(conn, nuevo, datos['email'])
                    except Exception as e:
                        print(f"⚠️ Cobro {ref}: no se pudo enviar el correo: {e}")
                        enviado = False
                    if enviado:
                        flash(f'Cobro {ref} creado y enviado por correo a {datos["email"]}.', 'success')
                    else:
                        flash(f'Cobro {ref} creado, pero NO se pudo enviar el correo. Usa “Copiar enlace” o WhatsApp.',
                              'warning')
                else:
                    flash(f'Cobro {ref} creado. Copia el enlace o envíalo por WhatsApp o correo.', 'success')
                return redirect(url_for('admin_cobros', nuevo=nuevo_id))

        filtro = (request.args.get('estado') or 'todos').strip().lower()
        if filtro not in ('todos', *COBRO_ESTADOS.keys()):
            filtro = 'todos'
        filas = conn.execute('SELECT * FROM cobros_personalizados ORDER BY created_at DESC LIMIT 200').fetchall() or []
    finally:
        conn.close()

    cobros = []
    for c in filas:
        c = dict(c)
        c['ref'] = _ref_cobro(c['id'])
        c['monto'] = _monto_cobro_str(c['monto_usd'])
        c['link'] = _link_cobro(c['token'])
        c['estado_label'] = COBRO_ESTADOS.get(c.get('estado'), c.get('estado'))
        cobros.append(c)
    conteos = {k: sum(1 for c in cobros if c['estado'] == k) for k in COBRO_ESTADOS}
    try:
        nuevo = int(request.args.get('nuevo') or 0)
    except ValueError:
        nuevo = 0
    return render_template('admin_cobros.html', cobros=cobros, conteos=conteos, filtro=filtro,
                           estados=COBRO_ESTADOS, errores=errores, datos=datos, nuevo=nuevo,
                           paypal_modo=PAYPAL_MODE, paypal_ok=PAYPAL_API_OK,
                           monto_max=COBRO_MONTO_MAX), (400 if errores else 200)


@app.route('/admin/cobros/<int:cobro_id>/enviar-email', methods=['POST'])
@login_required
@rate_limit(max_requests=10, window=60)
def admin_cobro_enviar_email(cobro_id):
    """Envía (o reenvía) por correo el enlace de un cobro pendiente."""
    email = (request.form.get('email') or '').strip().lower()[:120]
    if not email or not validate_email(email):
        flash('Escribe un correo válido para enviar el cobro.', 'warning')
        return redirect(url_for('admin_cobros'))
    conn = get_db_connection()
    try:
        _cobros_tabla(conn)
        c = conn.execute('SELECT * FROM cobros_personalizados WHERE id = %s', (cobro_id,)).fetchone()
        if not c or c.get('estado') != 'pendiente':
            flash('Ese cobro ya no está pendiente: no se envió el correo.', 'warning')
            return redirect(url_for('admin_cobros'))
        try:
            ok = _cobro_enviar_y_marcar(conn, c, email)
        except Exception as e:
            print(f"⚠️ Cobro {_ref_cobro(cobro_id)}: no se pudo enviar el correo: {e}")
            ok = False
    finally:
        conn.close()
    if ok:
        flash(f'Cobro {_ref_cobro(cobro_id)} enviado por correo a {email}.', 'success')
    else:
        flash('No se pudo enviar el correo. Inténtalo de nuevo o usa WhatsApp.', 'danger')
    return redirect(url_for('admin_cobros', nuevo=cobro_id))


@app.route('/admin/cobros/<int:cobro_id>/anular', methods=['POST'])
@login_required
def admin_cobro_anular(cobro_id):
    """Anula un cobro que todavía no se ha pagado (el enlace deja de aceptar pagos)."""
    conn = get_db_connection()
    try:
        _cobros_tabla(conn)
        cur = conn.execute("UPDATE cobros_personalizados SET estado = 'anulado' WHERE id = %s AND estado = 'pendiente'",
                           (cobro_id,))
        conn.commit()
        if getattr(cur, 'rowcount', 0):
            flash(f'Cobro {_ref_cobro(cobro_id)} anulado. El enlace ya no acepta pagos.', 'success')
        else:
            flash('Ese cobro no se puede anular (ya fue pagado o anulado).', 'warning')
    finally:
        conn.close()
    return redirect(url_for('admin_cobros'))


@app.route('/pagar/<token>')
@rate_limit(max_requests=30, window=60)
def cobro_pagar(token):
    """Página pública de un cobro personalizado (el enlace que se envía por WhatsApp)."""
    conn = get_db_connection()
    try:
        _cobros_tabla(conn)
        c = _cobro_por_token(conn, token)
    finally:
        conn.close()
    if not c:
        return render_template('cobro_pagar.html', cobro=None), 404
    cobro = dict(c)
    cobro['ref'] = _ref_cobro(cobro['id'])
    cobro['monto'] = _monto_cobro_str(cobro['monto_usd'])
    botones = _paypal_botones_activos()
    return render_template('cobro_pagar.html', cobro=cobro, botones=botones,
                           client_id=PAYPAL_CLIENT_ID if botones else '', paypal_modo=PAYPAL_MODE)


@app.route('/pagar/<token>/orden', methods=['POST'])
@rate_limit(max_requests=10, window=60)
def cobro_paypal_orden(token):
    if not _paypal_botones_activos():
        return jsonify({'error': 'no_disponible'}), 403
    conn = get_db_connection()
    try:
        _cobros_tabla(conn)
        c = _cobro_por_token(conn, token)
        if not c or c.get('estado') != 'pendiente':
            return jsonify({'error': 'no_pendiente'}), 409
        ref = _ref_cobro(c['id'])
        order_id = _paypal_crear_orden(ref, c['id'], c['concepto'], c['paciente'], _monto_cobro_str(c['monto_usd']))
        if not order_id:
            return jsonify({'error': 'paypal'}), 502
        conn.execute('UPDATE cobros_personalizados SET paypal_order_id = %s, paypal_modo = %s WHERE id = %s',
                     (order_id, PAYPAL_MODE, c['id']))
        conn.commit()
    finally:
        conn.close()
    return jsonify({'id': order_id})


@app.route('/pagar/<token>/capturar', methods=['POST'])
@rate_limit(max_requests=10, window=60)
def cobro_paypal_capturar(token):
    if not _paypal_botones_activos():
        return jsonify({'error': 'no_disponible'}), 403
    order_id = ((request.get_json(silent=True) or {}).get('orderID') or '').strip()
    conn = get_db_connection()
    try:
        _cobros_tabla(conn)
        c = _cobro_por_token(conn, token)
        # Solo se captura la última orden creada para este cobro (no se puede usar una orden ajena)
        if not c or c.get('estado') != 'pendiente' or not order_id or order_id != c.get('paypal_order_id'):
            return jsonify({'error': 'orden_invalida'}), 400
        ref = _ref_cobro(c['id'])
        monto = _monto_cobro_str(c['monto_usd'])
        res = _paypal_capturar_orden(order_id, ref, monto)
        if res.get('error') == 'rechazado':
            return jsonify({'error': 'rechazado', 'reintentar': True}), 422
        if res.get('error'):
            return jsonify({'error': res['error']}), 502 if res['error'] == 'paypal' else 422
        try:
            conn.execute('''UPDATE cobros_personalizados
                            SET estado = %s, paypal_capture_id = %s, paypal_email = %s, paypal_nombre = %s,
                                paypal_modo = %s, pagado_at = CASE WHEN %s = 'pagado' THEN NOW() ELSE pagado_at END
                            WHERE id = %s''',
                         (res['estado'], res['capture_id'], res['payer_email'][:120] or None,
                          res['payer_nombre'][:120] or None, PAYPAL_MODE, res['estado'], c['id']))
            conn.commit()
        except Exception as e:
            print(f"⚠️ Cobro {ref}: pago capturado pero no se guardó en la base de datos: {e}")
    finally:
        conn.close()
    try:
        _avisar_pago_confirmado(ref, {'titulo': c['concepto'], 'paciente': c['paciente'],
                                      'telefono': c.get('telefono') or 'No indicado'},
                                res['capture_id'], res['monto'], res['payer_nombre'], res['payer_email'],
                                estado=res['estado'])
    except Exception as e:
        print(f"⚠️ Cobro {ref}: no se pudo enviar el aviso de pago confirmado: {e}")
    return jsonify({'ok': True, 'estado': res['estado'], 'ref': ref, 'transaccion': res['capture_id']})


# Mensajes de error del formulario de pago (español / kreyòl)
_PAGO_ERRORES = {
    'es': {
        'opcion': 'Elige el tipo de consulta.',
        'no_disponible': 'Este pago aún no está disponible en línea. Escríbenos por WhatsApp.',
        'paciente': 'Escribe el nombre y apellido del paciente.',
        'telefono': 'Escribe un teléfono de RD válido (809, 829 u 849 + 7 dígitos).',
        'pagador': 'Revisa el nombre de quien paga (solo letras).',
        'pagador_telefono': 'Revisa tu teléfono (incluye el código de país).',
    },
    'ht': {
        'opcion': 'Chwazi ki tip konsiltasyon.',
        'no_disponible': 'Peman sa a poko disponib sou entènèt. Ekri nou sou WhatsApp.',
        'paciente': 'Ekri non ak siyati pasyan an.',
        'telefono': 'Ekri yon nimewo telefòn Dominikani ki valab (809, 829 oswa 849 + 7 chif).',
        'pagador': 'Verifye non moun k ap peye a (lèt sèlman).',
        'pagador_telefono': 'Verifye telefòn ou (mete kòd peyi a).',
    },
    'en': {
        'opcion': 'Choose the type of appointment.',
        'no_disponible': "Online payment isn't available for this option yet. Please message us on WhatsApp.",
        'paciente': "Enter the patient's first and last name.",
        'telefono': 'Enter a valid Dominican phone number (809, 829 or 849 + 7 digits).',
        'pagador': 'Please check the payer name (letters only).',
        'pagador_telefono': 'Please check your phone number (include the country code).',
    },
}


@app.route('/pagar-consulta', methods=['GET', 'POST'])
@rate_limit(max_requests=10, window=60)
def pagar_consulta():
    if request.method == 'GET' and idioma_actual() == 'ht':
        # La versión en kreyòl tiene su propia dirección: /peye-konsiltasyon
        return redirect(_ruta_sin_idioma('pagar_consulta_ht'), code=301)
    return _pagina_pago_consulta(idioma_actual())


@app.route('/peye-konsiltasyon', methods=['GET', 'POST'])
@rate_limit(max_requests=10, window=60)
def pagar_consulta_ht():
    """Misma página de pago, en kreyòl (familias haitianas en el exterior)."""
    if request.method == 'GET' and idioma_actual() != 'es':
        # /ht/peye-konsiltasyon -> /peye-konsiltasyon ; /en/peye-konsiltasyon -> /en/pagar-consulta
        if idioma_actual() == 'ht':
            return redirect(_ruta_sin_idioma('pagar_consulta_ht'), code=301)
        return redirect('/' + idioma_actual() + _ruta_sin_idioma('pagar_consulta'), code=301)
    return _pagina_pago_consulta('ht')


def _pagina_pago_consulta(lang):
    msg = _PAGO_ERRORES[lang]
    endpoint = 'pagar_consulta_ht' if lang == 'ht' else 'pagar_consulta'
    botones_api = _paypal_botones_activos()
    opciones = {k: dict(v, disponible=bool(v['link']) or botones_api) for k, v in PAGO_CONSULTA_OPCIONES.items()}
    if request.method == 'GET':
        return render_template('pagar_consulta.html', opciones=opciones, errores={}, datos={}, lang=lang)

    f = request.form
    datos = {
        'opcion': (f.get('opcion') or '').strip(),
        'paciente': ' '.join((f.get('paciente') or '').split())[:80],
        'telefono': (f.get('telefono') or '').strip()[:25],
        'pagador': ' '.join((f.get('pagador') or '').split())[:80],
        'pagador_telefono': ' '.join((f.get('pagador_telefono') or '').split())[:25],
    }
    if (f.get('website') or '').strip():          # campo trampa: solo lo llenan los bots
        return redirect(url_for(endpoint))
    errores = {}
    if datos['opcion'] not in PAGO_CONSULTA_OPCIONES:
        errores['opcion'] = msg['opcion']
    elif not opciones[datos['opcion']]['disponible']:
        errores['opcion'] = msg['no_disponible']
    if not _RE_NOMBRE_PAGO.match(datos['paciente']) or len(datos['paciente'].split()) < 2:
        errores['paciente'] = msg['paciente']
    telefono = _telefono_rd(datos['telefono'])
    if not telefono:
        errores['telefono'] = msg['telefono']
    if datos['pagador'] and not _RE_NOMBRE_PAGO.match(datos['pagador']):
        errores['pagador'] = msg['pagador']
    pagador_telefono, tel_ok = _telefono_internacional(datos['pagador_telefono'])
    if not tel_ok:
        errores['pagador_telefono'] = msg['pagador_telefono']
    if errores:
        return render_template('pagar_consulta.html', opciones=opciones, errores=errores, datos=datos,
                               lang=lang), 400

    client_ip = request.headers.get('X-Forwarded-For', request.remote_addr or '').split(',')[0].strip()
    pago_id = None
    try:
        pago_id = _guardar_pago_consulta(datos['opcion'], datos['paciente'], telefono, datos['pagador'],
                                         pagador_telefono, client_ip)
    except Exception as e:
        print(f"⚠️ pagar-consulta: no se pudo guardar el registro: {type(e).__name__}: {e}")
    ref = f"PC-{pago_id:05d}" if pago_id else f"PC-{secrets.token_hex(3).upper()}"
    try:
        _avisar_pago_consulta(ref, datos['opcion'], datos['paciente'], telefono, datos['pagador'],
                              pagador_telefono, lang=lang, con_api=botones_api)
    except Exception as e:
        print(f"⚠️ pagar-consulta {ref}: no se pudo avisar a la doctora: {e}")
    o = opciones[datos['opcion']]
    if botones_api:
        # Lo que la orden de PayPal necesita queda en la sesión: el navegador no puede cambiar monto ni referencia
        session['pago_paypal'] = {'id': pago_id, 'ref': ref, 'opcion': datos['opcion'],
                                  'paciente': datos['paciente'], 'telefono': telefono,
                                  'pagador_telefono': pagador_telefono}
    return render_template('pagar_consulta.html', opciones=opciones, errores={}, datos=datos, lang=lang,
                           paso_paypal={'ref': ref, 'titulo': o['titulo'], 'monto': o['monto'],
                                        'link': o['link'], 'paciente': datos['paciente'], 'telefono': telefono,
                                        'api': botones_api, 'client_id': PAYPAL_CLIENT_ID if botones_api else '',
                                        'modo': PAYPAL_MODE})


@app.route('/articulos')
def articulos_lista():
    return render_template('articulos.html', articulos=_articulos_publicados())


@app.route('/articulos/<slug>')
def articulo_detalle(slug):
    a = None
    if re.fullmatch(r'[a-z0-9-]{1,120}', slug or ''):
        conn = get_db_connection()
        try:
            a = _articulo_desde_fila(_art_sql(conn, "SELECT * FROM articulos WHERE slug = %s AND estado = 'publicado'",
                                              (slug,)).fetchone())
        finally:
            conn.close()
    if not a:
        # 404 real (para que Google lo quite si se despublicó), mostrando los demás artículos
        return render_template('articulos.html', articulos=_articulos_publicados(), no_encontrado=True), 404
    return _render_articulo(a)


@app.route('/admin/messages')
@login_required
def admin_messages():
    """Gestión de mensajes"""
    conn = get_db_connection()
    messages = conn.execute('SELECT * FROM contact_messages ORDER BY created_at DESC').fetchall()
    conn.close()
    
    return render_template('admin_messages.html', messages=messages)

@app.route('/admin/chatbot-faq')
@login_required
def admin_chatbot_faq():
    """Visor del dataset de FAQs del chatbot (temas/preguntas/respuestas)."""
    import json
    dataset_path = os.path.join(app.root_path, 'static', 'data', 'chatbot_faq_dataset.json')
    items = []
    try:
        with open(dataset_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
            raw = data.get('faq_dataset') or []
            if isinstance(raw, list):
                items = raw
    except Exception:
        items = []

    def s(v):
        if v is None:
            return ''
        return str(v)

    normalized = []
    for it in items:
        if not isinstance(it, dict):
            continue
        urg_raw = it.get('urgencia')
        urg_norm = s(urg_raw).strip().lower()
        urg_bool = (urg_raw is True) or (urg_norm in ('alta', 'urgencia', 'urgente', 'emergencia', 'true', '1', 'si', 'sí'))
        normalized.append({
            'categoria': s(it.get('categoria')).strip().lower(),
            'intencion': s(it.get('intencion')).strip().lower(),
            'pregunta': s(it.get('pregunta')).strip(),
            'respuesta': s(it.get('respuesta')).strip(),
            'urgencia': urg_bool,
            'urgencia_nivel': urg_norm,
            'conversion': s(it.get('conversion')).strip().lower(),
        })

    # Orden preferido de temas para UI
    preferred = ['embarazo', 'ginecologia', 'infecciones', 'anticonceptivos', 'postparto', 'fertilidad', 'urgencias']
    cats = sorted({x['categoria'] for x in normalized if x.get('categoria')})
    cats = [c for c in preferred if c in cats] + [c for c in cats if c not in preferred]

    grouped = {c: [] for c in cats}
    for it in normalized:
        c = it.get('categoria') or ''
        if not c:
            continue
        grouped.setdefault(c, []).append(it)

    return render_template('admin_chatbot_faq.html', grouped=grouped, cats=cats, total=len(normalized))

@app.route('/admin/chatbot-faq.json')
@login_required
def admin_chatbot_faq_download_json():
    """Descargar dataset FAQ del chatbot (opcional por categoría) en JSON."""
    import json
    from flask import Response

    cat = (request.args.get('cat') or '').strip().lower()
    dataset_path = os.path.join(app.root_path, 'static', 'data', 'chatbot_faq_dataset.json')
    items = []
    try:
        with open(dataset_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
            raw = data.get('faq_dataset') or []
            if isinstance(raw, list):
                items = raw
    except Exception:
        items = []

    def s(v):
        if v is None:
            return ''
        return str(v)

    normalized = []
    for it in items:
        if not isinstance(it, dict):
            continue
        urg_raw = it.get('urgencia')
        urg_norm = s(urg_raw).strip().lower()
        urg_bool = (urg_raw is True) or (urg_norm in ('alta', 'urgencia', 'urgente', 'emergencia', 'true', '1', 'si', 'sí'))
        normalized.append({
            'categoria': s(it.get('categoria')).strip().lower(),
            'intencion': s(it.get('intencion')).strip().lower(),
            'pregunta': s(it.get('pregunta')).strip(),
            'variaciones': it.get('variaciones') if isinstance(it.get('variaciones'), list) else [],
            'respuesta': s(it.get('respuesta')).strip(),
            'urgencia': urg_bool,
            'urgencia_nivel': urg_norm,
            'conversion': s(it.get('conversion')).strip().lower(),
        })

    if cat:
        filtered = [x for x in normalized if x.get('categoria') == cat]
        payload = {'faq_dataset': filtered, 'categoria': cat, 'total': len(filtered)}
        filename = f'chatbot_faq_{cat}.json'
    else:
        payload = {'faq_dataset': normalized, 'total': len(normalized)}
        filename = 'chatbot_faq_dataset.json'

    body = json.dumps(payload, ensure_ascii=False, indent=2)
    resp = Response(body, mimetype='application/json; charset=utf-8')
    resp.headers['Content-Disposition'] = f'attachment; filename=\"{filename}\"'
    resp.headers['Cache-Control'] = 'no-store'
    return resp

@app.route('/admin/visor-pagina')
@login_required
def admin_visor_pagina():
    """Página para seleccionar el tema de la página principal"""
    tema_actual = obtener_configuracion('tema_principal', 'original')
    return render_template('admin_visor_pagina.html', tema_actual=tema_actual)

@app.route('/admin/visor-pagina/guardar', methods=['POST'])
@login_required
def guardar_tema_pagina():
    """Guardar el tema seleccionado"""
    nuevo_tema = request.form.get('theme', 'original')
    
    # Validar que sea un tema válido
    if nuevo_tema not in ['original', 'mes_patria', 'san_valentin', 'mes_mujer', 'cancer_mama', 'navidad', 'ano_nuevo']:
        flash('Tema inválido', 'error')
        return redirect(url_for('admin_visor_pagina'))
    
    # Guardar en base de datos
    if actualizar_configuracion('tema_principal', nuevo_tema):
        # Nombres de temas
        nombres_temas = {
            'original': 'Diseño Original',
            'mes_patria': 'Mes de la Patria',
            'san_valentin': 'San Valentín',
            'mes_mujer': 'Mes de la Mujer',
            'cancer_mama': 'Cáncer de Mama',
            'navidad': 'Navidad',
            'ano_nuevo': 'Año Nuevo',
        }
        nombre_tema = nombres_temas.get(nuevo_tema, 'Diseño Original')
        flash(f'✅ Tema actualizado a: {nombre_tema}', 'success')
    else:
        flash('Error al guardar la configuración', 'error')
    
    return redirect(url_for('admin_visor_pagina'))

def _validar_fecha_hora_cita_admin(appointment_date, appointment_time, exclude_appointment_id=None):
    """Validar fecha/hora al reprogramar desde el panel."""
    from datetime import date, datetime, timedelta, time as time_cls

    if not appointment_date or not appointment_time:
        return False, 'Selecciona fecha y hora.'

    def _norm_hora(val):
        if val is None:
            return None
        if isinstance(val, timedelta):
            total = int(val.total_seconds())
            hh, rem = divmod(total, 3600)
            return f'{hh:02d}:{(rem // 60):02d}'
        if isinstance(val, time_cls):
            return val.strftime('%H:%M')
        s = str(val).strip()
        return s[:5] if len(s) >= 5 and s[2] == ':' else s

    try:
        fecha_cita = date.fromisoformat(str(appointment_date)[:10])
    except Exception:
        return False, 'Fecha inválida.'

    hora_n = _norm_hora(appointment_time)
    if not hora_n:
        return False, 'Hora inválida.'

    hoy_rd = obtener_fecha_rd()
    max_cita = fecha_maxima_cita_rd(hoy_rd)
    if fecha_cita < hoy_rd:
        return False, 'La fecha no puede ser anterior a hoy.'
    if fecha_cita > max_cita:
        return False, f'La fecha no puede ser más de {CITA_FECHA_MAX_DIAS} días desde hoy.'

    cfg_dia = horario_del_dia(fecha_cita.weekday())
    if not cfg_dia or not cfg_dia.get('enabled'):
        return False, 'Ese día no está disponible para citas.'
    if fecha_bloqueada(fecha_cita):
        return False, 'Ese día la doctora no atiende (día bloqueado en Horario de citas).'

    slots_ok = generar_slots_horario(
        cfg_dia['start_time'], cfg_dia['end_time'], cfg_dia.get('slot_minutes') or 30
    )
    if hora_n not in slots_ok:
        return False, 'Esa hora no está en el horario disponible.'

    fecha_s = fecha_cita.isoformat()
    conn = get_db_connection()
    try:
        ocupadas = conn.execute(
            '''SELECT id, appointment_time FROM appointments
               WHERE appointment_date = %s AND status != %s''',
            (fecha_s, 'cancelled'),
        ).fetchall() or []
    finally:
        conn.close()

    for row in ocupadas:
        rid = row.get('id') if isinstance(row, dict) else row[0]
        if exclude_appointment_id and int(rid) == int(exclude_appointment_id):
            continue
        raw = row.get('appointment_time') if isinstance(row, dict) else row[1]
        if _norm_hora(raw) == hora_n:
            return False, 'Ese horario ya está ocupado.'

    hora_db = hora_n + ':00' if len(hora_n) == 5 else hora_n
    return True, {'fecha': fecha_s, 'hora': hora_db, 'hora_display': hora_n}


@app.route('/admin/appointments/<int:appointment_id>/reagendar', methods=['POST'])
@login_required
def reagendar_appointment(appointment_id):
    """Cambiar fecha/hora de una cita y notificar al paciente por email."""
    data = request.get_json(silent=True) or {}
    new_date = (data.get('appointment_date') or request.form.get('appointment_date') or '').strip()
    new_time = (data.get('appointment_time') or request.form.get('appointment_time') or '').strip()
    notify_raw = data.get('notify', request.form.get('notify', True))
    if isinstance(notify_raw, str):
        notify = notify_raw.lower() in ('1', 'true', 'yes', 'on')
    else:
        notify = bool(notify_raw)

    conn = get_db_connection()
    try:
        appointment = conn.execute(
            'SELECT * FROM appointments WHERE id = %s',
            (appointment_id,),
        ).fetchone()
        if not appointment:
            return jsonify({'success': False, 'error': 'Cita no encontrada'}), 404

        status = (appointment.get('status') or '').strip().lower()
        if status not in ('pending', 'confirmed'):
            return jsonify({'success': False, 'error': 'Solo se pueden reprogramar citas pendientes o confirmadas.'}), 400

        if (appointment.get('appointment_type') or '').strip().lower() == 'emergencia' or appointment.get('emergency_datetime'):
            return jsonify({'success': False, 'error': 'Las citas de emergencia no se reprograman desde aquí.'}), 400

        ok, result = _validar_fecha_hora_cita_admin(new_date, new_time, exclude_appointment_id=appointment_id)
        if not ok:
            return jsonify({'success': False, 'error': result}), 400

        fecha_nueva = result['fecha']
        hora_nueva = result['hora']
        fecha_ant = appointment.get('appointment_date')
        hora_ant = appointment.get('appointment_time')

        def _same_slot(f, h, f2, h2):
            fs1 = str(f or '')[:10]
            fs2 = str(f2 or '')[:10]
            if fs1 != fs2:
                return False
            return str(h or '')[:5] == str(h2 or '')[:5]

        if _same_slot(fecha_nueva, hora_nueva, fecha_ant, hora_ant):
            return jsonify({'success': True, 'message': 'La fecha y hora son las mismas.', 'email_sent': False, 'unchanged': True})

        conn.execute(
            'UPDATE appointments SET appointment_date = %s, appointment_time = %s WHERE id = %s',
            (fecha_nueva, hora_nueva, appointment_id),
        )
        conn.commit()

        email_sent = False
        email_paciente = (appointment.get('email') or '').strip().lower()
        if notify and email_paciente:
            email_sent = enviar_email_confirmacion_cita(
                email_paciente,
                appointment.get('first_name'),
                appointment.get('last_name'),
                fecha_nueva,
                hora_nueva,
                appointment.get('appointment_type'),
                'rescheduled',
                appointment.get('reason'),
                appointment_id=appointment_id,
                force=True,
                fecha_anterior=fecha_ant,
                hora_anterior=hora_ant,
            )

        return jsonify({
            'success': True,
            'message': 'Cita reprogramada.',
            'appointment_date': fecha_nueva,
            'appointment_time': result['hora_display'],
            'email_sent': email_sent,
            'email_missing': not bool(email_paciente),
        })
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        print(f'❌ Reagendar cita #{appointment_id}: {e}')
        return jsonify({'success': False, 'error': str(e)}), 500
    finally:
        conn.close()


@app.route('/admin/appointments/<int:appointment_id>/update', methods=['POST'])
@login_required
def update_appointment_status(appointment_id):
    """Actualizar estado de cita y enviar notificación al paciente"""
    new_status = (request.form.get('status') or '').strip().lower()
    
    conn = get_db_connection()
    
    # Obtener datos de la cita antes de actualizar
    appointment = conn.execute(
        'SELECT * FROM appointments WHERE id = %s',
        (appointment_id,)
    ).fetchone()
    
    if not appointment:
        flash('Cita no encontrada', 'error')
        conn.close()
        return _redirect_admin_appointments()

    # Nota corta interna (solo para el consultorio; no se envía al paciente)
    trae_nota = 'admin_note' in request.form
    nota = ' '.join((request.form.get('admin_note') or '').split())[:255]
    nota_cambio = trae_nota and nota != (appointment.get('admin_note') or '')

    def _guardar_nota():
        try:
            conn.execute('UPDATE appointments SET admin_note = %s WHERE id = %s', (nota or None, appointment_id))
            conn.commit()
            return True
        except Exception as e:
            print(f"⚠️ No se pudo guardar la nota de la cita {appointment_id}: {e}")
            return False

    old_status = (appointment.get('status') or 'pending').strip().lower()
    if old_status == new_status:
        if nota_cambio:
            ok_nota = _guardar_nota()
            conn.close()
            if ok_nota:
                flash('Nota guardada.' if nota else 'Nota borrada.', 'success')
            else:
                flash('No se pudo guardar la nota.', 'warning')
            return _redirect_admin_appointments()
        conn.close()
        flash('El estado ya estaba actualizado. No se reenvió correo.', 'info')
        return _redirect_admin_appointments()

    if new_status == 'completed':
        ok_completed, err_completed = puede_marcar_cita_completada(appointment)
        if not ok_completed:
            conn.close()
            flash(err_completed, 'warning')
            return _redirect_admin_appointments()

    # Actualizar estado
    conn.execute('UPDATE appointments SET status = %s WHERE id = %s', (new_status, appointment_id))
    conn.commit()
    if nota_cambio and not _guardar_nota():
        flash('El estado se guardó, pero la nota no.', 'warning')
    conn.close()
    
    # Enviar email de confirmación al paciente si tiene email
    email_paciente = (appointment.get('email') or '').strip().lower()
    if email_paciente:
        nombre = appointment['first_name']
        apellido = appointment['last_name']
        fecha = appointment['appointment_date'] if appointment['appointment_date'] else appointment['emergency_datetime']
        hora = appointment['appointment_time']
        tipo = appointment['appointment_type']
        motivo = appointment['reason'] if appointment['reason'] else None
        
        email_ok = enviar_email_confirmacion_cita(
            email_paciente, nombre, apellido, fecha, hora, tipo, new_status, motivo,
            appointment_id=appointment_id,
        )
        if email_ok:
            flash(f'Estado de la cita actualizado y notificación enviada a {nombre} {apellido}', 'success')
        else:
            flash(f'Estado actualizado, pero no se pudo enviar el email a {email_paciente}', 'warning')
    else:
        flash('Estado de la cita actualizado (paciente sin email registrado)', 'warning')

    return _redirect_admin_appointments()

@app.route('/admin/appointments/<int:appointment_id>/status', methods=['POST'])
@login_required
def update_appointment_status_ajax(appointment_id):
    """Actualizar estado de cita via AJAX (JSON)"""
    try:
        data = request.get_json()
        new_status = (data.get('status') or '').strip().lower()
        
        # Validar el estado
        valid_statuses = ['pending', 'confirmed', 'completed', 'cancelled']
        if new_status not in valid_statuses:
            return jsonify({'success': False, 'error': 'Estado inválido'}), 400
        
        conn = get_db_connection()
        
        # Obtener datos de la cita antes de actualizar
        appointment = conn.execute(
            'SELECT * FROM appointments WHERE id = %s',
            (appointment_id,)
        ).fetchone()
        
        if not appointment:
            conn.close()
            return jsonify({'success': False, 'error': 'Cita no encontrada'}), 404

        old_status = (appointment.get('status') or 'pending').strip().lower()
        if old_status == new_status:
            conn.close()
            return jsonify({
                'success': True,
                'message': f'El estado ya era: {new_status}',
                'email_sent': False,
                'skipped_duplicate': True,
            })

        if new_status == 'completed':
            ok_completed, err_completed = puede_marcar_cita_completada(appointment)
            if not ok_completed:
                conn.close()
                return jsonify({'success': False, 'error': err_completed}), 400
        
        # Actualizar estado
        conn.execute('UPDATE appointments SET status = %s WHERE id = %s', (new_status, appointment_id))
        conn.commit()
        conn.close()
        
        email_paciente = (appointment.get('email') or '').strip().lower()
        email_ok = False
        if email_paciente:
            nombre = appointment['first_name']
            apellido = appointment['last_name']
            fecha = appointment['appointment_date'] if appointment['appointment_date'] else appointment['emergency_datetime']
            hora = appointment['appointment_time']
            tipo = appointment['appointment_type']
            motivo = appointment['reason'] if appointment['reason'] else None
            
            email_ok = enviar_email_confirmacion_cita(
                email_paciente, nombre, apellido, fecha, hora, tipo, new_status, motivo,
                appointment_id=appointment_id,
            )
        
        return jsonify({
            'success': True,
            'message': f'Estado actualizado a: {new_status}',
            'email_sent': bool(email_ok),
            'new_status': new_status,
            'has_patient_email': bool(email_paciente),
            'patient_email': email_paciente or None,
        })
        
    except Exception as e:
        print(f"Error al actualizar estado de cita: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/admin/appointments/<int:appointment_id>/delete', methods=['POST'])
@login_required
def delete_appointment(appointment_id):
    """Eliminar una cita permanentemente"""
    try:
        conn = get_db_connection()
        
        # Obtener datos de la cita antes de eliminar (para el log)
        appointment = conn.execute(
            'SELECT * FROM appointments WHERE id = %s',
            (appointment_id,)
        ).fetchone()
        
        if not appointment:
            conn.close()
            flash('Cita no encontrada', 'error')
            return _redirect_admin_appointments()
        
        # Eliminar la cita
        conn.execute('DELETE FROM appointments WHERE id = %s', (appointment_id,))
        try:
            # Si MySQL reutiliza el id, el registro viejo bloquearía el correo de la cita nueva
            conn.execute('DELETE FROM appointment_email_log WHERE appointment_id = %s', (appointment_id,))
        except Exception:
            pass
        conn.commit()
        conn.close()
        
        print(f"✅ Cita eliminada: ID={appointment_id}, Paciente: {appointment['first_name']} {appointment['last_name']}")
        flash(f'Cita de {appointment["first_name"]} {appointment["last_name"]} eliminada correctamente', 'success')
        
        return _redirect_admin_appointments()
        
    except Exception as e:
        print(f"❌ Error al eliminar cita: {e}")
        flash(f'Error al eliminar la cita: {str(e)}', 'error')
        return _redirect_admin_appointments()

@app.route('/admin/messages/<int:message_id>/mark-read', methods=['POST'])
@login_required
def mark_message_read(message_id):
    """Marcar mensaje como leído"""
    try:
        conn = get_db_connection()
        # Usar backticks para escapar la palabra reservada 'read' en MySQL
        conn.execute('UPDATE contact_messages SET `read` = 1 WHERE id = %s', (message_id,))
        conn.commit()
        conn.close()
        
        print(f"✅ Mensaje {message_id} marcado como leído")
        return jsonify({'success': True})
    except Exception as e:
        print(f"❌ Error al marcar mensaje como leído: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/admin/messages/<int:message_id>/delete', methods=['POST'])
@login_required
def delete_message(message_id):
    """Eliminar un mensaje permanentemente"""
    try:
        conn = get_db_connection()
        
        # Obtener datos del mensaje antes de eliminar (para el log)
        message = conn.execute(
            'SELECT * FROM contact_messages WHERE id = %s',
            (message_id,)
        ).fetchone()
        
        if not message:
            conn.close()
            flash('Mensaje no encontrado', 'error')
            return redirect(url_for('admin_messages'))
        
        # Eliminar el mensaje
        conn.execute('DELETE FROM contact_messages WHERE id = %s', (message_id,))
        conn.commit()
        conn.close()
        
        print(f"✅ Mensaje eliminado: ID={message_id}, De: {message['name']} ({message['email']})")
        flash(f'Mensaje de {message["name"]} eliminado correctamente', 'success')
        
        return redirect(url_for('admin_messages'))
        
    except Exception as e:
        print(f"❌ Error al eliminar mensaje: {e}")
        flash(f'Error al eliminar el mensaje: {str(e)}', 'error')
        return redirect(url_for('admin_messages'))

@app.route('/admin/messages/<int:message_id>/block-sender', methods=['POST'])
@login_required
def block_sender(message_id):
    """Bloquear remitente de un mensaje (agregar a lista negra)"""
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # Crear tabla si no existe (por si acaso)
        try:
            cursor.execute(adapt_sql_for_database('''
                CREATE TABLE IF NOT EXISTS email_blacklist (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    email VARCHAR(255) UNIQUE NOT NULL,
                    blocked_by VARCHAR(255) NOT NULL,
                    reason TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            '''))
            conn.commit()
        except Exception as table_error:
            print(f"⚠️ Advertencia al crear tabla: {table_error}")
        
        # Obtener el email del mensaje
        message = conn.execute(
            'SELECT email, name FROM contact_messages WHERE id = %s',
            (message_id,)
        ).fetchone()
        
        if not message:
            conn.close()
            return jsonify({'success': False, 'error': 'Mensaje no encontrado'}), 404
        
        email = message['email'].strip().lower()
        name = message['name']
        
        # Verificar si ya está bloqueado
        existing = conn.execute(
            'SELECT id FROM email_blacklist WHERE email = %s',
            (email,)
        ).fetchone()
        
        if existing:
            conn.close()
            return jsonify({'success': False, 'error': 'Este email ya está bloqueado'}), 400
        
        # Agregar a lista negra
        conn.execute('''
            INSERT INTO email_blacklist (email, blocked_by, reason)
            VALUES (%s, %s, %s)
        ''', (email, current_user.email, f'Bloqueado desde mensaje de {name}'))
        
        conn.commit()
        conn.close()
        
        print(f"🚫 Email bloqueado: {email} por {current_user.email}")
        return jsonify({'success': True, 'email': email})
        
    except Exception as e:
        print(f"❌ Error al bloquear remitente: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/admin/blacklist')
@login_required
def admin_blacklist():
    """Ver lista negra de emails"""
    conn = get_db_connection()
    blacklist = conn.execute('''
        SELECT * FROM email_blacklist 
        ORDER BY created_at DESC
    ''').fetchall()
    conn.close()
    
    return render_template('admin_blacklist.html', blacklist=blacklist)

@app.route('/admin/blacklist/<int:blacklist_id>/unblock', methods=['POST'])
@login_required
def unblock_email(blacklist_id):
    """Desbloquear un email de la lista negra"""
    try:
        conn = get_db_connection()
        
        # Obtener el email antes de eliminarlo
        entry = conn.execute(
            'SELECT email FROM email_blacklist WHERE id = %s',
            (blacklist_id,)
        ).fetchone()
        
        if not entry:
            conn.close()
            return jsonify({'success': False, 'error': 'Entrada no encontrada'}), 404
        
        email = entry['email']
        
        # Eliminar de la lista negra
        conn.execute('DELETE FROM email_blacklist WHERE id = %s', (blacklist_id,))
        conn.commit()
        conn.close()
        
        print(f"✅ Email desbloqueado: {email}")
        return jsonify({'success': True, 'email': email})
        
    except Exception as e:
        print(f"❌ Error al desbloquear email: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/admin/messages/<int:message_id>/reply', methods=['POST'])
@login_required
def reply_to_message(message_id):
    """Enviar respuesta a un mensaje desde el dashboard"""
    try:
        data = request.get_json()
        to_email = data.get('to_email')
        subject = data.get('subject')
        message_text = data.get('message')
        
        if not all([to_email, subject, message_text]):
            return jsonify({'success': False, 'error': 'Faltan campos requeridos'}), 400
        
        # Verificar configuración de email
        if not EMAIL_CONFIGURED:
            return jsonify({'success': False, 'error': 'Email no configurado en el servidor'}), 500
        
        # Crear HTML profesional para el email
        html_content = f"""
        <!DOCTYPE html>
        <html lang="es">
        <head>
            <meta charset="UTF-8">
            <meta name="viewport" content="width=device-width, initial-scale=1.0">
        </head>
        <body style="margin: 0; padding: 0; font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; background-color: #F8F4F5;">
            <table width="100%" cellpadding="0" cellspacing="0" style="background-color: #F8F4F5; padding: 30px 15px;">
                <tr>
                    <td align="center">
                        <table width="600" cellpadding="0" cellspacing="0" style="max-width: 600px; width: 100%; background-color: white; border-radius: 15px; box-shadow: 0 4px 20px rgba(0,0,0,0.08);">
                            <tr>
                                <td>
                                    <!-- Header -->
                                    <div style="background: linear-gradient(135deg, #CEB0B7 0%, #B89CA3 100%); padding: 30px; text-align: center; border-radius: 15px 15px 0 0;">
                                        <h1 style="color: white; margin: 0; font-size: 28px; font-weight: 700;">
                                            Dra. Shirley Ramírez
                                        </h1>
                                        <p style="color: rgba(255,255,255,0.95); margin: 8px 0 0 0; font-size: 14px;">
                                            Ginecóloga • Obstetra • Salud Femenina
                                        </p>
                                    </div>
                                    
                                    <!-- Content -->
                                    <div style="padding: 35px 30px;">
                                        <div style="color: #282828; line-height: 1.8; font-size: 15px; white-space: pre-wrap;">
                                            {message_text}
                                        </div>
                                    </div>
                                    
                                    <!-- Footer -->
                                    <div style="background-color: #F2E2E6; padding: 25px; text-align: center; border-radius: 0 0 15px 15px; margin-top: 20px;">
                                        <div style="border-top: 2px solid #CEB0B7; padding-top: 20px; margin-bottom: 15px;">
                                            <p style="color: #ACACAD; font-size: 14px; margin: 8px 0; font-weight: 600;">
                                                📞 829-740-5073 | 📧 dra.ramirezr@gmail.com
                                            </p>
                                            <p style="color: #ACACAD; font-size: 13px; margin: 8px 0;">
                                                📍 Santo Domingo | República Dominicana
                                            </p>
                                        </div>
                                        <div style="margin-top: 15px;">
                                            <a href="https://www.linkedin.com/in/shirley-ramirez-montero-a10964168/" 
                                               style="display: inline-block; margin: 0 8px; color: #CEB0B7; text-decoration: none; font-size: 20px;">
                                                🔗 LinkedIn
                                            </a>
                                            <a href="https://www.instagram.com/dra.ramirezr/" 
                                               style="display: inline-block; margin: 0 8px; color: #CEB0B7; text-decoration: none; font-size: 20px;">
                                                📷 Instagram
                                            </a>
                                        </div>
                                        <p style="color: #999; font-size: 11px; margin: 15px 0 0 0;">
                                            &copy; 2025 Dra. Shirley Ramírez • Todos los derechos reservados
                                        </p>
                                    </div>
                                </td>
                            </tr>
                        </table>
                    </td>
                </tr>
            </table>
        </body>
        </html>
        """
        
        # Enviar email usando SendGrid
        success = send_email_api(
            to_email=to_email,
            subject=subject,
            html_content=html_content
        )
        
        if success:
            print(f"✅ Respuesta enviada a {to_email} desde dashboard por {current_user.email}")
            return jsonify({'success': True})
        else:
            return jsonify({'success': False, 'error': 'Error al enviar el email'}), 500
        
    except Exception as e:
        print(f"❌ Error al responder mensaje: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500

# ==================== FACTURACIÓN ROUTES ====================
@app.route('/facturacion')
@login_required
def facturacion_menu():
    """Menú principal de facturación"""
    return render_template('facturacion/menu.html')


def _dgii_get_config(conn):
    row = conn.execute('SELECT * FROM dgii_config WHERE id = 1').fetchone()
    return dict(row) if row else None


# Fechas que DGII TesteCF rechazó (145). En pre-certificación usan 31-12-2028.
_DGII_VENC_DEFAULTS_INVALIDOS = frozenset({
    "31-12-2026", "31-12-2027", "31/12/2026", "31/12/2027",
    "13-12-2026", "13-12-2027", "13-12-2028",
    "13/12/2026", "13/12/2027", "13/12/2028",
})
# Secuencia TesteCF (Comunidad de Ayuda DGII): 31/12/2028.
_DGII_VENC_AUTORIZADA = "31-12-2028"


def _dgii_fecha_vencimiento_efectiva(conn, cfg=None):
    """
    Fecha que se envía a DGII. En PRUEBAS corrige fechas 145 a 31-12-2028.
    """
    from dgii.ecf_builder import normalize_fecha_vencimiento_secuencia

    cfg = cfg or _dgii_get_config(conn) or {}
    raw = (cfg.get("fecha_vencimiento_secuencia") or os.getenv("DGII_FECHA_VENCIMIENTO_SEC") or "").strip()
    norm = normalize_fecha_vencimiento_secuencia(raw) or ""
    ambiente = (cfg.get("ambiente") or os.getenv("DGII_AMBIENTE") or "PRUEBAS").strip().upper()
    if ambiente == "PRUEBAS" and (
        (not norm) or (norm in _DGII_VENC_DEFAULTS_INVALIDOS) or (raw in _DGII_VENC_DEFAULTS_INVALIDOS)
    ):
        norm = _DGII_VENC_AUTORIZADA
        if cfg.get("cert_path") or cfg.get("id"):
            try:
                merged = dict(cfg)
                merged["fecha_vencimiento_secuencia"] = norm
                _dgii_save_config(conn, merged)
            except Exception as e:
                print(f"⚠️ No se pudo persistir fecha e-CF {norm}: {e}")
    return norm


def _ecf_timbre_for_factura(conn, factura_id):
    try:
        envio = conn.execute(
            'SELECT * FROM ecf_envios WHERE factura_id = %s ORDER BY id DESC LIMIT 1',
            (factura_id,),
        ).fetchone()
        if not envio:
            return None
        from dgii.qr import timbre_from_envio
        return timbre_from_envio(dict(envio))
    except Exception as e:
        print(f"⚠️ Timbre e-CF factura {factura_id}: {e}")
        return None


def _ecf_timbre_for_nota_credito(conn, nota_id):
    try:
        envio = conn.execute(
            'SELECT * FROM ecf_envios WHERE nota_credito_id = %s ORDER BY id DESC LIMIT 1',
            (nota_id,),
        ).fetchone()
        if not envio:
            return None
        from dgii.qr import timbre_from_envio
        return timbre_from_envio(dict(envio))
    except Exception as e:
        print(f"⚠️ Timbre e-CF nota de crédito {nota_id}: {e}")
        return None


def _centro_medico_por_medico(conn, medico_id):
    centro = conn.execute(
        '''
        SELECT c.nombre, c.direccion
        FROM medico_centro mc
        JOIN centros_medicos c ON mc.centro_id = c.id
        WHERE mc.medico_id = %s AND mc.es_defecto = 1 AND mc.activo = 1 AND c.activo = 1
        LIMIT 1
        ''',
        (medico_id,),
    ).fetchone()
    if not centro:
        centro = conn.execute(
            '''
            SELECT c.nombre, c.direccion
            FROM medico_centro mc
            JOIN centros_medicos c ON mc.centro_id = c.id
            WHERE mc.medico_id = %s AND mc.activo = 1 AND c.activo = 1
            LIMIT 1
            ''',
            (medico_id,),
        ).fetchone()
    if not centro:
        return {
            'nombre': 'Centro Oriental de Ginecología y Obstetricia',
            'direccion': 'Zona Oriental, República Dominicana',
        }
    return dict(centro)


def _codigo_modificacion_etiqueta(codigo) -> str:
    c = int(codigo or 0)
    if c == 1:
        return '1 — Anula el NCF modificado (total)'
    if c == 3:
        return '3 — Corrige montos del NCF (parcial)'
    return str(c)


def _dgii_save_config(conn, fields: dict):
    existing = conn.execute('SELECT id FROM dgii_config WHERE id = 1').fetchone()
    cols = [
        'ambiente', 'rnc_emisor', 'razon_social_emisor', 'direccion_emisor',
        'fecha_vencimiento_secuencia',
        'cert_path', 'cert_fingerprint', 'cert_not_after',
        'passphrase_encrypted', 'last_test_at', 'last_test_json',
    ]
    values = [fields.get(c) for c in cols]
    if existing:
        sets = ', '.join(f'{c} = %s' for c in cols)
        conn.execute(f'UPDATE dgii_config SET {sets} WHERE id = 1', values)
    else:
        placeholders = ', '.join(['%s'] * (len(cols) + 1))
        conn.execute(
            f"INSERT INTO dgii_config (id, {', '.join(cols)}) VALUES ({placeholders})",
            [1] + values,
        )
    try:
        conn.commit()
    except Exception:
        pass


def _next_unused_ncf(conn, ncf_row):
    """
    Next NCF that is not already on any invoice (even anulada)
    and whose mapped eNCF was not already sent to DGII.
    """
    from dgii.ecf_builder import build_encf, map_tipoe_cf

    prefijo = (ncf_row.get('prefijo') or '').strip()
    tam = int(ncf_row.get('tamaño') or ncf_row.get('tamano') or 11)
    candidato = int(ncf_row.get('ultimo_numero') or 0) + 1
    tipoe = map_tipoe_cf(prefijo, ncf_row.get('tipo') or '')

    for _ in range(5000):
        completo = f"{prefijo}{str(candidato).zfill(tam)}"
        used_factura = conn.execute(
            '''
            SELECT id FROM facturas
            WHERE ncf_numero = %s OR ncf = %s
            LIMIT 1
            ''',
            (completo, completo),
        ).fetchone()
        used_nc = None
        try:
            used_nc = conn.execute(
                'SELECT id FROM notas_credito WHERE ncf_numero = %s LIMIT 1',
                (completo,),
            ).fetchone()
        except Exception:
            used_nc = None
        encf = build_encf(tipoe, candidato)
        used_ecf = None
        try:
            used_ecf = conn.execute(
                'SELECT id FROM ecf_envios WHERE encf = %s LIMIT 1',
                (encf,),
            ).fetchone()
        except Exception:
            used_ecf = None
        if not used_factura and not used_nc and not used_ecf:
            return candidato, completo, encf
        candidato += 1
    raise ValueError('No hay secuencia NCF/e-CF libre. Revisa el último número en Maestra NCF.')


def _ecf_estado_aceptable(estado: str) -> bool:
    e = (estado or '').lower()
    if not e:
        return False
    if any(x in e for x in ('rechaz', 'rejected', 'error', 'fallid')):
        return False
    return True


def _ncf_factura_es_papel_fiscal(factura) -> bool:
    """NCF de factura emitida en papel (sin obligación de e-CF previo)."""
    ref = (factura.get('ncf_numero') or factura.get('ncf') or '').strip().upper()
    return ref.startswith(('B01', 'B02', 'B14', 'B15'))


def _factura_puede_nota_credito(conn, factura_id: int):
    """
    Facturas activas con saldo acreditable.
    - e-CF 31/45 aceptado/enviado → nota electrónica E34.
    - NCF papel B01/B14/B15 sin e-CF válido → nota NCF B04 (registro local, sin envío DGII).
    Sin límite de días (independiente de edición 30 días / anulación 59).
    """
    factura = conn.execute(
        'SELECT * FROM facturas WHERE id = %s AND activo = 1',
        (factura_id,),
    ).fetchone()
    if not factura:
        return False, 'Factura no encontrada o anulada.'
    pendiente = _monto_pendiente_acreditar_factura(conn, factura_id)
    if pendiente <= 0:
        return False, 'No queda saldo por acreditar en esta factura.'

    ecf = conn.execute(
        '''
        SELECT * FROM ecf_envios
        WHERE factura_id = %s AND tipoe_cf IN (31, 45)
        ORDER BY id DESC LIMIT 1
        ''',
        (factura_id,),
    ).fetchone()
    if ecf and ecf.get('encf'):
        estado = (ecf.get('estado') or '').strip()
        if _ecf_estado_aceptable(estado) or ecf.get('track_id'):
            return True, {
                'modo': 'ecf',
                'ecf': dict(ecf),
                'ncf_modificado': ecf.get('encf'),
            }
        return False, (
            'El e-CF de esta factura está rechazado o sin acuse. '
            'Actualiza el estado en DGII antes de emitir la nota de crédito.'
        )

    if _ncf_factura_es_papel_fiscal(factura):
        ncf_orig = (factura.get('ncf_numero') or factura.get('ncf') or '').strip()
        return True, {
            'modo': 'papel',
            'ecf': None,
            'ncf_modificado': ncf_orig,
        }

    return False, (
        'La factura no tiene e-CF fiscal (E31/E45) ni NCF en papel B01/B14/B15. '
        'No se puede generar nota de crédito desde el sistema para este comprobante.'
    )


def _monto_acreditado_factura(conn, factura_id: int) -> float:
    try:
        row = conn.execute(
            '''
            SELECT COALESCE(SUM(total), 0) AS t FROM notas_credito
            WHERE factura_id = %s AND activo = 1
            ''',
            (factura_id,),
        ).fetchone()
        return float(row['t'] or 0) if row else 0.0
    except Exception:
        return 0.0


def _monto_pendiente_acreditar_factura(conn, factura_id: int) -> float:
    factura = conn.execute('SELECT total FROM facturas WHERE id = %s', (factura_id,)).fetchone()
    if not factura:
        return 0.0
    total_f = float(factura['total'] or 0)
    return max(0.0, round(total_f - _monto_acreditado_factura(conn, factura_id), 2))


def _monto_acreditado_linea(conn, facturas_detalle_id: int) -> float:
    try:
        row = conn.execute(
            '''
            SELECT COALESCE(SUM(ncd.monto), 0) AS t
            FROM notas_credito_detalle ncd
            JOIN notas_credito nc ON nc.id = ncd.nota_credito_id AND nc.activo = 1
            WHERE ncd.facturas_detalle_id = %s
            ''',
            (facturas_detalle_id,),
        ).fetchone()
        return float(row['t'] or 0) if row else 0.0
    except Exception:
        return 0.0


def _ncf_maestra_nota_credito(conn, modo='ecf'):
    """Secuencia activa E34 (electrónico) o B04 (papel)."""
    modo = (modo or 'ecf').strip().lower()
    if modo == 'papel':
        rows = conn.execute(
            '''
            SELECT * FROM ncf
            WHERE activo = 1
              AND (
                UPPER(prefijo) LIKE 'B04%%'
                OR (UPPER(tipo) LIKE '%%NOTA%%' AND UPPER(tipo) LIKE '%%CR%%' AND UPPER(prefijo) LIKE 'B04%%')
              )
            ORDER BY id DESC
            '''
        ).fetchall()
    else:
        rows = conn.execute(
            '''
            SELECT * FROM ncf
            WHERE activo = 1
              AND (
                UPPER(prefijo) LIKE 'E34%%'
                OR (UPPER(tipo) LIKE '%%NOTA%%' AND UPPER(tipo) LIKE '%%CR%%' AND UPPER(prefijo) LIKE 'E34%%')
              )
            ORDER BY id DESC
            '''
        ).fetchall()
    return rows[0] if rows else None


@app.route('/facturacion/dgii/certificado', methods=['GET', 'POST'])
@login_required
def facturacion_dgii_certificado():
    """Cargar certificado PKCS#12 y correr batería automática de pruebas DGII (Fase A)."""
    _ensure_facturacion_schema()
    from dgii.config import get_ambiente, get_urls
    from dgii.cert_store import (
        encrypt_passphrase,
        decrypt_passphrase,
        inspect_pkcs12,
        modernize_pkcs12_bytes,
        save_pkcs12_file,
        format_not_after,
    )

    if current_user.perfil not in ('Administrador', 'Nivel 2'):
        flash('No tienes permiso para configurar factura electrónica DGII.', 'warning')
        return redirect(url_for('facturacion_menu'))

    ambiente = get_ambiente()
    test_result = None
    conn = get_db_connection()
    cfg = _dgii_get_config(conn) or {}

    # Suggest vencimiento from active fiscal NCF if DGII config empty
    sugerencia_fecha_venc = ''
    try:
        from dgii.ecf_builder import normalize_fecha_vencimiento_secuencia
        ncf_sug = conn.execute(
            """
            SELECT fecha_fin FROM ncf
            WHERE activo = 1 AND fecha_fin IS NOT NULL
              AND (prefijo LIKE 'B01%%' OR prefijo LIKE 'E31%%' OR UPPER(tipo) LIKE '%%FISCAL%%')
            ORDER BY id DESC LIMIT 1
            """
        ).fetchone()
        if ncf_sug and ncf_sug.get('fecha_fin'):
            sugerencia_fecha_venc = normalize_fecha_vencimiento_secuencia(ncf_sug['fecha_fin']) or ''
    except Exception:
        sugerencia_fecha_venc = ''

    if request.method == 'POST':
        # Lazy: signing / HTTP tests only on upload or retest
        from dgii.tests_runner import run_dgii_pruebas
        from dgii.ecf_builder import normalize_fecha_vencimiento_secuencia
        accion = (request.form.get('accion') or 'upload').strip()
        rnc_emisor = sanitize_input(request.form.get('rnc_emisor') or '', 20)
        razon_social = sanitize_input(request.form.get('razon_social_emisor') or '', 200)
        direccion = sanitize_input(request.form.get('direccion_emisor') or '', 255)
        ambiente_form = (request.form.get('ambiente') or ambiente).strip().upper()
        if ambiente_form not in ('PRUEBAS', 'CERTIFICACION', 'PRODUCCION'):
            ambiente_form = 'PRUEBAS'
        fecha_venc_raw = (request.form.get('fecha_vencimiento_secuencia') or '').strip()
        dia_v = (request.form.get('venc_dia') or '').strip()
        mes_v = (request.form.get('venc_mes') or '').strip()
        anio_v = (request.form.get('venc_anio') or '').strip()
        if dia_v and mes_v and anio_v:
            fecha_venc_raw = f"{dia_v.zfill(2)}-{mes_v.zfill(2)}-{anio_v}"
        fecha_venc = normalize_fecha_vencimiento_secuencia(fecha_venc_raw) or ''
        if fecha_venc_raw and not fecha_venc:
            flash('Fecha de vencimiento inválida. Día, mes y año (ejemplo: 13 / 12 / 2027).', 'warning')
            conn.close()
            return redirect(url_for('facturacion_dgii_certificado'))
        if not fecha_venc:
            fecha_venc = normalize_fecha_vencimiento_secuencia(cfg.get('fecha_vencimiento_secuencia')) or ''
        if accion == 'upload':
            ambiente_form = (request.form.get('ambiente') or 'PRUEBAS').strip().upper()
            if ambiente_form not in ('PRUEBAS', 'CERTIFICACION', 'PRODUCCION'):
                ambiente_form = 'PRUEBAS'

        try:
            if accion == 'upload':
                f = request.files.get('cert_file')
                passphrase = request.form.get('passphrase') or ''
                if not f or not f.filename:
                    flash('Selecciona el archivo .p12 o .pfx del certificado DGII.', 'warning')
                    conn.close()
                    return redirect(url_for('facturacion_dgii_certificado'))
                if not passphrase:
                    flash('Indica la contraseña del certificado.', 'warning')
                    conn.close()
                    return redirect(url_for('facturacion_dgii_certificado'))

                p12_bytes = f.read()
                if not p12_bytes or len(p12_bytes) < 64:
                    flash('El archivo del certificado parece vacío o inválido.', 'danger')
                    conn.close()
                    return redirect(url_for('facturacion_dgii_certificado'))

                # Step-by-step so failures show which stage broke
                try:
                    info = inspect_pkcs12(p12_bytes, passphrase)
                except Exception as e_insp:
                    raise ValueError(f"Al leer el certificado: {e_insp}") from e_insp

                # Keep original .p12 (legacy RC2). Modernize is optional / best-effort.
                try:
                    modern = modernize_pkcs12_bytes(p12_bytes, passphrase)
                    # Verify modernized file still loads before replacing
                    inspect_pkcs12(modern, passphrase)
                    p12_bytes = modern
                except Exception as e_mod:
                    print(f"⚠️ DGII: se guarda PKCS#12 original (modernizar omitido): {e_mod}")

                try:
                    cert_path = save_pkcs12_file(p12_bytes, f.filename)
                except Exception as e_save:
                    raise ValueError(f"Al guardar el certificado en disco: {e_save}") from e_save

                try:
                    enc = encrypt_passphrase(passphrase)
                except Exception as e_enc:
                    raise ValueError(f"Al cifrar la contraseña: {e_enc}") from e_enc

                try:
                    test_result = run_dgii_pruebas(
                        p12_bytes=p12_bytes,
                        passphrase=passphrase,
                        ambiente=ambiente_form,
                    )
                except Exception as e_test:
                    # Cert already saved; surface test crash without losing config
                    test_result = {
                        "ok": False,
                        "ambiente": ambiente_form,
                        "steps": [{"name": "Batería de pruebas", "ok": False, "detail": str(e_test)}],
                    }
                    print(f"⚠️ DGII pruebas: {e_test}")
                _dgii_save_config(conn, {
                    'ambiente': ambiente_form,
                    'rnc_emisor': rnc_emisor or cfg.get('rnc_emisor'),
                    'razon_social_emisor': razon_social or cfg.get('razon_social_emisor'),
                    'direccion_emisor': direccion or cfg.get('direccion_emisor'),
                    'fecha_vencimiento_secuencia': fecha_venc or None,
                    'cert_path': cert_path,
                    'cert_fingerprint': info.fingerprint_sha256,
                    'cert_not_after': format_not_after(info.not_after),
                    'passphrase_encrypted': enc,
                    'last_test_at': datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S'),
                    'last_test_json': json.dumps(test_result, ensure_ascii=False),
                })
                if not fecha_venc:
                    flash('Certificado guardado, pero falta la fecha de vencimiento de secuencia e-CF (evita error 145).', 'warning')
                elif test_result.get('ok'):
                    flash('Certificado cargado. Todas las pruebas DGII pasaron.', 'success')
                else:
                    flash('Certificado guardado, pero alguna prueba DGII falló. Revisa el detalle abajo.', 'warning')

            elif accion == 'guardar_datos':
                if not fecha_venc:
                    flash('Indica la fecha de vencimiento de secuencia e-CF (dd-mm-yyyy) exactamente como en DGII.', 'warning')
                    conn.close()
                    return redirect(url_for('facturacion_dgii_certificado'))
                _dgii_save_config(conn, {
                    'ambiente': ambiente_form,
                    'rnc_emisor': rnc_emisor or cfg.get('rnc_emisor'),
                    'razon_social_emisor': razon_social or cfg.get('razon_social_emisor'),
                    'direccion_emisor': direccion or cfg.get('direccion_emisor'),
                    'fecha_vencimiento_secuencia': fecha_venc,
                    'cert_path': cfg.get('cert_path'),
                    'cert_fingerprint': cfg.get('cert_fingerprint'),
                    'cert_not_after': cfg.get('cert_not_after'),
                    'passphrase_encrypted': cfg.get('passphrase_encrypted'),
                    'last_test_at': cfg.get('last_test_at'),
                    'last_test_json': cfg.get('last_test_json'),
                })
                flash(f'Datos e-CF guardados. Vencimiento secuencia: {fecha_venc} (día-mes-año).', 'success')

            elif accion == 'retest':
                if not cfg.get('cert_path') or not cfg.get('passphrase_encrypted'):
                    flash('Primero carga un certificado.', 'warning')
                    conn.close()
                    return redirect(url_for('facturacion_dgii_certificado'))
                passphrase = decrypt_passphrase(cfg['passphrase_encrypted'])
                test_result = run_dgii_pruebas(
                    cert_path=cfg['cert_path'],
                    passphrase=passphrase,
                    ambiente=cfg.get('ambiente') or ambiente_form,
                )
                _dgii_save_config(conn, {
                    'ambiente': cfg.get('ambiente') or ambiente_form,
                    'rnc_emisor': rnc_emisor or cfg.get('rnc_emisor'),
                    'razon_social_emisor': razon_social or cfg.get('razon_social_emisor'),
                    'direccion_emisor': direccion or cfg.get('direccion_emisor'),
                    'fecha_vencimiento_secuencia': fecha_venc or cfg.get('fecha_vencimiento_secuencia'),
                    'cert_path': cfg.get('cert_path'),
                    'cert_fingerprint': cfg.get('cert_fingerprint'),
                    'cert_not_after': cfg.get('cert_not_after'),
                    'passphrase_encrypted': cfg.get('passphrase_encrypted'),
                    'last_test_at': datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S'),
                    'last_test_json': json.dumps(test_result, ensure_ascii=False),
                })
                if test_result.get('ok'):
                    flash('Pruebas DGII ejecutadas: OK.', 'success')
                else:
                    flash('Pruebas DGII con errores. Revisa el detalle.', 'warning')
            else:
                flash('Acción no reconocida.', 'warning')
        except Exception as e:
            print(f"❌ DGII certificado: {e}")
            flash(f'Error al procesar el certificado: {e}', 'danger')
        finally:
            try:
                conn.close()
            except Exception:
                pass
        return redirect(url_for('facturacion_dgii_certificado'))

    # GET
    if not test_result and cfg.get('last_test_json'):
        try:
            test_result = json.loads(cfg['last_test_json'])
        except Exception:
            test_result = None

    has_cert = bool(cfg.get('cert_path') and cfg.get('cert_fingerprint'))
    urls = get_urls(cfg.get('ambiente') or ambiente)
    venc_guardada = (cfg.get('fecha_vencimiento_secuencia') or '').strip()
    venc_dia, venc_mes, venc_anio = '', '', ''
    if venc_guardada and len(venc_guardada) >= 10:
        parts = venc_guardada.replace('/', '-').split('-')
        if len(parts) == 3:
            venc_dia, venc_mes, venc_anio = parts[0], parts[1], parts[2]
    meses_es = {
        '01': 'enero', '02': 'febrero', '03': 'marzo', '04': 'abril',
        '05': 'mayo', '06': 'junio', '07': 'julio', '08': 'agosto',
        '09': 'septiembre', '10': 'octubre', '11': 'noviembre', '12': 'diciembre',
    }
    venc_legible = ''
    if venc_dia and venc_mes and venc_anio:
        venc_legible = f"{int(venc_dia)} de {meses_es.get(venc_mes.zfill(2), venc_mes)} de {venc_anio}"
    conn.close()
    return render_template(
        'facturacion/dgii_certificado.html',
        cfg=cfg,
        has_cert=has_cert,
        ambiente=cfg.get('ambiente') or ambiente,
        urls=urls,
        test_result=test_result,
        sugerencia_fecha_venc=sugerencia_fecha_venc,
        venc_dia=venc_dia,
        venc_mes=venc_mes,
        venc_anio=venc_anio,
        venc_legible=venc_legible,
    )


@app.route('/facturacion/dgii/ecf/<int:factura_id>/consultar', methods=['POST'])
@login_required
def facturacion_dgii_consultar_ecf(factura_id):
    """Reconsultar estado DGII por TrackId de una factura."""
    _ensure_facturacion_schema()
    from dgii.cert_store import decrypt_passphrase, read_pkcs12_file
    from dgii.client import autenticar, consultar_estado_trackid
    from dgii.ecf_builder import extract_motivos_respuesta

    if current_user.perfil not in ('Administrador', 'Nivel 2', 'Registro de Facturas'):
        flash('Sin permiso.', 'warning')
        return redirect(url_for('facturacion_historico'))

    conn = get_db_connection()
    try:
        envio = conn.execute(
            'SELECT * FROM ecf_envios WHERE factura_id = %s ORDER BY id DESC LIMIT 1',
            (factura_id,),
        ).fetchone()
        cfg = _dgii_get_config(conn) or {}
        if not envio or not envio.get('track_id'):
            flash('No hay TrackId DGII para esta factura.', 'warning')
            return redirect(url_for('facturacion_ver_factura', factura_id=factura_id))
        if not cfg.get('cert_path') or not cfg.get('passphrase_encrypted'):
            flash('Falta certificado DGII.', 'warning')
            return redirect(url_for('facturacion_ver_factura', factura_id=factura_id))

        p12 = read_pkcs12_file(cfg['cert_path'])
        passphrase = decrypt_passphrase(cfg['passphrase_encrypted'])
        token = autenticar(cfg.get('ambiente'), p12, passphrase)
        data = consultar_estado_trackid(envio['track_id'], token, cfg.get('ambiente'))
        estado = data.get('estado') or data.get('Estado') or data.get('status') or 'DESCONOCIDO'
        motivos = extract_motivos_respuesta(data)
        aceptado = str(estado).lower() not in ('rechazado', 'rejected', 'error')
        error_text = "; ".join(motivos) if (not aceptado and motivos) else None
        conn.execute(
            'UPDATE ecf_envios SET estado = %s, respuesta_json = %s, error_text = %s WHERE id = %s',
            (estado, json.dumps(data, ensure_ascii=False, default=str), error_text, envio['id']),
        )
        conn.commit()
        if not aceptado and motivos:
            flash(f'Estado DGII: {estado} · {"; ".join(motivos[:3])}', 'warning')
        else:
            flash(f'Estado DGII actualizado: {estado}', 'success')
    except Exception as e:
        flash(f'No se pudo consultar DGII: {e}', 'danger')
    finally:
        conn.close()
    return redirect(url_for('facturacion_ver_factura', factura_id=factura_id))


# ========== MAESTRA DE ARS ==========
@app.route('/facturacion/ars')
@login_required
def facturacion_ars():
    """Lista de ARS"""
    search = request.args.get('search', '')
    conn = get_db_connection()
    
    if search:
        search_pattern = f"%{search}%"
        ars_list = conn.execute(
            "SELECT * FROM ars WHERE (nombre_ars LIKE %s OR rnc LIKE %s) AND activo = 1 ORDER BY nombre_ars",
            (search_pattern, search_pattern)
        ).fetchall()
    else:
        ars_list = conn.execute('SELECT * FROM ars WHERE activo = 1 ORDER BY nombre_ars').fetchall()
    
    conn.close()
    return render_template('facturacion/ars.html', ars_list=ars_list, search=search)

@app.route('/facturacion/ars/nuevo', methods=['GET', 'POST'])
@login_required
def facturacion_ars_nuevo():
    """Crear nuevo ARS"""
    if request.method == 'POST':
        nombre_ars = sanitize_input(request.form['nombre_ars'], 200)
        rnc = sanitize_input(request.form['rnc'], 50)
        ncf_id_default = request.form.get('ncf_id_default', type=int)

        # Validación de caracteres (integridad)
        try:
            nombre_ars = _validate_or_raise(nombre_ars, _RE_TEXTO_GENERAL, 'Nombre del ARS', max_len=200)
            rnc = _validate_or_raise(rnc, _RE_RNC, 'RNC', max_len=50)
        except ValueError as ve:
            flash(f'❌ {str(ve)}', 'error')
            return redirect(url_for('facturacion_ars_nuevo'))
        
        if not nombre_ars or not rnc or not ncf_id_default:
            flash('Todos los campos son obligatorios (incluyendo el Tipo de NCF)', 'error')
            return redirect(url_for('facturacion_ars_nuevo'))

        conn = get_db_connection()

        # Validar que el NCF exista y esté activo
        ncf_exists = conn.execute(
            'SELECT id FROM ncf WHERE id = %s AND activo = 1',
            (ncf_id_default,)
        ).fetchone()
        if not ncf_exists:
            conn.close()
            flash('El NCF seleccionado no es válido', 'error')
            return redirect(url_for('facturacion_ars_nuevo'))
        
        conn.execute(
            'INSERT INTO ars (nombre_ars, rnc, ncf_id_default) VALUES (%s, %s, %s)',
            (nombre_ars, rnc, ncf_id_default)
        )
        conn.commit()
        conn.close()
        
        flash('ARS creado exitosamente', 'success')
        return redirect(url_for('facturacion_ars'))
    
    conn = get_db_connection()
    ncf_list = conn.execute('SELECT * FROM ncf WHERE activo = 1 ORDER BY tipo, prefijo').fetchall()
    conn.close()
    return render_template('facturacion/ars_form.html', ars=None, ncf_list=ncf_list)

@app.route('/facturacion/ars/<int:ars_id>/editar', methods=['GET', 'POST'])
@login_required
def facturacion_ars_editar(ars_id):
    """Editar ARS"""
    conn = get_db_connection()
    
    if request.method == 'POST':
        nombre_ars = sanitize_input(request.form['nombre_ars'], 200)
        rnc = sanitize_input(request.form['rnc'], 50)
        ncf_id_default = request.form.get('ncf_id_default', type=int)

        # Validación de caracteres (integridad)
        try:
            nombre_ars = _validate_or_raise(nombre_ars, _RE_TEXTO_GENERAL, 'Nombre del ARS', max_len=200)
            rnc = _validate_or_raise(rnc, _RE_RNC, 'RNC', max_len=50)
        except ValueError as ve:
            flash(f'❌ {str(ve)}', 'error')
            return redirect(url_for('facturacion_ars_editar', ars_id=ars_id))
        
        if not nombre_ars or not rnc or not ncf_id_default:
            flash('Todos los campos son obligatorios (incluyendo el Tipo de NCF)', 'error')
            return redirect(url_for('facturacion_ars_editar', ars_id=ars_id))

        # Validar que el NCF exista y esté activo
        ncf_exists = conn.execute(
            'SELECT id FROM ncf WHERE id = %s AND activo = 1',
            (ncf_id_default,)
        ).fetchone()
        if not ncf_exists:
            conn.close()
            flash('El NCF seleccionado no es válido', 'error')
            return redirect(url_for('facturacion_ars_editar', ars_id=ars_id))
        
        conn.execute(
            'UPDATE ars SET nombre_ars = %s, rnc = %s, ncf_id_default = %s WHERE id = %s',
            (nombre_ars, rnc, ncf_id_default, ars_id)
        )
        conn.commit()
        conn.close()
        
        flash('ARS actualizado exitosamente', 'success')
        return redirect(url_for('facturacion_ars'))
    
    ars = conn.execute('SELECT * FROM ars WHERE id = %s', (ars_id,)).fetchone()
    ncf_list = conn.execute('SELECT * FROM ncf WHERE activo = 1 ORDER BY tipo, prefijo').fetchall()
    conn.close()
    
    return render_template('facturacion/ars_form.html', ars=ars, ncf_list=ncf_list)

@app.route('/facturacion/ars/<int:ars_id>/eliminar', methods=['POST'])
@login_required
def facturacion_ars_eliminar(ars_id):
    """Eliminar ARS (soft delete)"""
    conn = get_db_connection()
    # Verificar si tiene códigos ARS relacionados
    result = conn.execute('SELECT COUNT(*) FROM codigo_ars WHERE ars_id = %s AND activo = 1', (ars_id,)).fetchone()
    relacionados = result[list(result.keys())[0]] if isinstance(result, dict) else result[0]
    
    if relacionados > 0:
        conn.close()
        flash(f'No se puede eliminar. Hay {relacionados} código(s) ARS asociados.', 'error')
        return redirect(url_for('facturacion_ars'))
    
    conn.execute('UPDATE ars SET activo = 0 WHERE id = %s', (ars_id,))
    conn.commit()
    conn.close()
    
    flash('ARS eliminado exitosamente', 'success')
    return redirect(url_for('facturacion_ars'))

# ========== MAESTRA DE MÉDICOS ==========
@app.route('/facturacion/medicos')
@login_required
def facturacion_medicos():
    """Lista de Médicos"""
    search = request.args.get('search', '')
    conn = get_db_connection()
    
    if search:
        search_pattern = f"%{search}%"
        medicos_list = conn.execute(
            "SELECT * FROM medicos WHERE (nombre LIKE %s OR cedula LIKE %s OR especialidad LIKE %s) AND activo = 1 ORDER BY nombre",
            (search_pattern, search_pattern, search_pattern)
        ).fetchall()
    else:
        medicos_list = conn.execute('SELECT * FROM medicos WHERE activo = 1 ORDER BY nombre').fetchall()
    
    conn.close()
    return render_template('facturacion/medicos.html', medicos_list=medicos_list, search=search)

@app.route('/facturacion/medicos/nuevo', methods=['GET', 'POST'])
@login_required
def facturacion_medicos_nuevo():
    """Crear nuevo Médico"""
    if request.method == 'POST':
        nombre = sanitize_input(request.form['nombre'], 200)
        especialidad = sanitize_input(request.form['especialidad'], 100)
        cedula = sanitize_input(request.form['cedula'], 50)
        exequatur = sanitize_input(request.form.get('exequatur', ''), 50)
        email = sanitize_input(request.form.get('email', ''), 100)
        factura = 1 if request.form.get('factura') == '1' else 0
        
        if not nombre or not especialidad or not cedula:
            flash('Nombre, Especialidad y Cédula son obligatorios', 'error')
            return redirect(url_for('facturacion_medicos_nuevo'))
        
        # Validar email si se proporciona
        if email and not validate_email(email):
            flash('Formato de email inválido', 'error')
            return redirect(url_for('facturacion_medicos_nuevo'))
        
        conn = get_db_connection()
        
        # Verificar si la cédula ya existe
        existe = conn.execute('SELECT id FROM medicos WHERE cedula = %s', (cedula,)).fetchone()
        if existe:
            conn.close()
            flash('Ya existe un médico con esa cédula', 'error')
            return redirect(url_for('facturacion_medicos_nuevo'))
        
        # Verificar si el email ya existe (si se proporciona)
        if email:
            existe_email = conn.execute('SELECT id FROM medicos WHERE email = %s', (email,)).fetchone()
            if existe_email:
                conn.close()
                flash('Ya existe un médico con ese correo electrónico', 'error')
                return redirect(url_for('facturacion_medicos_nuevo'))
        
        # Verificar si el exequatur ya existe (si se proporciona)
        if exequatur:
            existe_exequatur = conn.execute('SELECT id FROM medicos WHERE exequatur = %s', (exequatur,)).fetchone()
            if existe_exequatur:
                conn.close()
                flash('Ya existe un médico con ese exequátur', 'error')
                return redirect(url_for('facturacion_medicos_nuevo'))
        
        conn.execute('INSERT INTO medicos (nombre, especialidad, cedula, exequatur, email, factura) VALUES (%s, %s, %s, %s, %s, %s)', 
                    (nombre, especialidad, cedula, exequatur, email, factura))
        conn.commit()
        conn.close()
        
        flash('Médico creado exitosamente', 'success')
        return redirect(url_for('facturacion_medicos'))
    
    return render_template('facturacion/medicos_form.html', medico=None)

@app.route('/facturacion/medicos/<int:medico_id>/editar', methods=['GET', 'POST'])
@login_required
def facturacion_medicos_editar(medico_id):
    """Editar Médico"""
    conn = get_db_connection()
    
    if request.method == 'POST':
        nombre = sanitize_input(request.form['nombre'], 200)
        especialidad = sanitize_input(request.form['especialidad'], 100)
        cedula = sanitize_input(request.form['cedula'], 50)
        exequatur = sanitize_input(request.form.get('exequatur', ''), 50)
        email = sanitize_input(request.form.get('email', ''), 100)
        factura = 1 if request.form.get('factura') == '1' else 0
        
        if not nombre or not especialidad or not cedula:
            flash('Nombre, Especialidad y Cédula son obligatorios', 'error')
            return redirect(url_for('facturacion_medicos_editar', medico_id=medico_id))
        
        # Validar email si se proporciona
        if email and not validate_email(email):
            flash('Formato de email inválido', 'error')
            return redirect(url_for('facturacion_medicos_editar', medico_id=medico_id))
        
        # Verificar si la cédula ya existe en otro médico
        existe = conn.execute('SELECT id FROM medicos WHERE cedula = %s AND id != %s', (cedula, medico_id)).fetchone()
        if existe:
            conn.close()
            flash('Ya existe otro médico con esa cédula', 'error')
            return redirect(url_for('facturacion_medicos_editar', medico_id=medico_id))
        
        # Verificar si el email ya existe en otro médico (si se proporciona)
        if email:
            existe_email = conn.execute('SELECT id FROM medicos WHERE email = %s AND id != %s', (email, medico_id)).fetchone()
            if existe_email:
                conn.close()
                flash('Ya existe otro médico con ese correo electrónico', 'error')
                return redirect(url_for('facturacion_medicos_editar', medico_id=medico_id))
        
        # Verificar si el exequatur ya existe en otro médico (si se proporciona)
        if exequatur:
            existe_exequatur = conn.execute('SELECT id FROM medicos WHERE exequatur = %s AND id != %s', (exequatur, medico_id)).fetchone()
            if existe_exequatur:
                conn.close()
                flash('Ya existe otro médico con ese exequátur', 'error')
                return redirect(url_for('facturacion_medicos_editar', medico_id=medico_id))
        
        conn.execute('UPDATE medicos SET nombre = %s, especialidad = %s, cedula = %s, exequatur = %s, email = %s, factura = %s WHERE id = %s', 
                    (nombre, especialidad, cedula, exequatur, email, factura, medico_id))
        conn.commit()
        conn.close()
        
        flash('Médico actualizado exitosamente', 'success')
        return redirect(url_for('facturacion_medicos'))
    
    medico = conn.execute('SELECT * FROM medicos WHERE id = %s', (medico_id,)).fetchone()
    conn.close()
    
    return render_template('facturacion/medicos_form.html', medico=medico)

@app.route('/facturacion/medicos/<int:medico_id>/eliminar', methods=['POST'])
@login_required
def facturacion_medicos_eliminar(medico_id):
    """Eliminar Médico (soft delete)"""
    conn = get_db_connection()
    # Verificar si tiene códigos ARS relacionados
    result = conn.execute('SELECT COUNT(*) FROM codigo_ars WHERE medico_id = %s AND activo = 1', (medico_id,)).fetchone()
    relacionados = result[list(result.keys())[0]] if isinstance(result, dict) else result[0]
    
    if relacionados > 0:
        conn.close()
        flash(f'No se puede eliminar. Hay {relacionados} código(s) ARS asociados.', 'error')
        return redirect(url_for('facturacion_medicos'))
    
    conn.execute('UPDATE medicos SET activo = 0 WHERE id = %s', (medico_id,))
    conn.commit()
    conn.close()
    
    flash('Médico eliminado exitosamente', 'success')
    return redirect(url_for('facturacion_medicos'))

# ========== MAESTRA DE CÓDIGO ARS ==========
@app.route('/facturacion/codigo-ars')
@login_required
def facturacion_codigo_ars():
    """Lista de Códigos ARS"""
    search = request.args.get('search', '')
    conn = get_db_connection()
    
    if search:
        search_pattern = f"%{search}%"
        codigos_list = conn.execute("""
            SELECT ca.*, m.nombre as medico_nombre, a.nombre_ars 
            FROM codigo_ars ca
            JOIN medicos m ON ca.medico_id = m.id
            JOIN ars a ON ca.ars_id = a.id
            WHERE (m.nombre LIKE %s OR a.nombre_ars LIKE %s OR ca.codigo_ars LIKE %s) AND ca.activo = 1
            ORDER BY m.nombre, a.nombre_ars
        """, (search_pattern, search_pattern, search_pattern)).fetchall()
    else:
        codigos_list = conn.execute('''
            SELECT ca.*, m.nombre as medico_nombre, a.nombre_ars 
            FROM codigo_ars ca
            JOIN medicos m ON ca.medico_id = m.id
            JOIN ars a ON ca.ars_id = a.id
            WHERE ca.activo = 1
            ORDER BY m.nombre, a.nombre_ars
        ''').fetchall()
    
    conn.close()
    return render_template('facturacion/codigo_ars.html', codigos_list=codigos_list, search=search)

@app.route('/facturacion/codigo-ars/nuevo', methods=['GET', 'POST'])
@login_required
def facturacion_codigo_ars_nuevo():
    """Crear nuevo Código ARS"""
    conn = get_db_connection()
    
    if request.method == 'POST':
        medico_id = request.form.get('medico_id')
        ars_id = request.form.get('ars_id')
        codigo_ars = sanitize_input(request.form['codigo_ars'], 50)
        
        if not medico_id or not ars_id or not codigo_ars:
            flash('Todos los campos son obligatorios', 'error')
            return redirect(url_for('facturacion_codigo_ars_nuevo'))
        
        # Verificar si ya existe la combinación médico-ars
        existe = conn.execute('SELECT id FROM codigo_ars WHERE medico_id = %s AND ars_id = %s AND activo = 1', 
                             (medico_id, ars_id)).fetchone()
        if existe:
            conn.close()
            flash('Ya existe un código para esta combinación de médico y ARS', 'error')
            return redirect(url_for('facturacion_codigo_ars_nuevo'))
        
        # Verificar si ya existe la combinación codigo_ars + ars_id
        existe_codigo = conn.execute('SELECT id FROM codigo_ars WHERE codigo_ars = %s AND ars_id = %s AND activo = 1', 
                                     (codigo_ars, ars_id)).fetchone()
        if existe_codigo:
            conn.close()
            flash('Ya existe ese código para la ARS seleccionada', 'error')
            return redirect(url_for('facturacion_codigo_ars_nuevo'))
        
        conn.execute('INSERT INTO codigo_ars (medico_id, ars_id, codigo_ars) VALUES (%s, %s, %s)', 
                    (medico_id, ars_id, codigo_ars))
        conn.commit()
        conn.close()
        
        flash('Código ARS creado exitosamente', 'success')
        return redirect(url_for('facturacion_codigo_ars'))
    
    # Obtener listas para los select
    medicos = conn.execute('SELECT id, nombre, especialidad FROM medicos WHERE activo = 1 ORDER BY nombre').fetchall()
    ars_list = conn.execute('''
        SELECT 
            a.id,
            a.nombre_ars,
            a.ncf_id_default,
            n.tipo as ncf_tipo,
            n.prefijo as ncf_prefijo
        FROM ars a
        LEFT JOIN ncf n ON a.ncf_id_default = n.id AND n.activo = 1
        WHERE a.activo = 1
        ORDER BY a.nombre_ars
    ''').fetchall()
    conn.close()
    
    return render_template('facturacion/codigo_ars_form.html', codigo=None, medicos=medicos, ars_list=ars_list)

@app.route('/facturacion/codigo-ars/<int:codigo_id>/editar', methods=['GET', 'POST'])
@login_required
def facturacion_codigo_ars_editar(codigo_id):
    """Editar Código ARS"""
    conn = get_db_connection()
    
    if request.method == 'POST':
        medico_id = request.form.get('medico_id')
        ars_id = request.form.get('ars_id')
        codigo_ars = sanitize_input(request.form['codigo_ars'], 50)
        
        if not medico_id or not ars_id or not codigo_ars:
            flash('Todos los campos son obligatorios', 'error')
            return redirect(url_for('facturacion_codigo_ars_editar', codigo_id=codigo_id))
        
        # Verificar si ya existe la combinación en otro registro
        existe = conn.execute('SELECT id FROM codigo_ars WHERE medico_id = %s AND ars_id = %s AND id != %s AND activo = 1', 
                             (medico_id, ars_id, codigo_id)).fetchone()
        if existe:
            conn.close()
            flash('Ya existe un código para esta combinación de médico y ARS', 'error')
            return redirect(url_for('facturacion_codigo_ars_editar', codigo_id=codigo_id))
        
        # Verificar si ya existe la combinación codigo_ars + ars_id en otro registro
        existe_codigo = conn.execute('SELECT id FROM codigo_ars WHERE codigo_ars = %s AND ars_id = %s AND id != %s AND activo = 1', 
                                     (codigo_ars, ars_id, codigo_id)).fetchone()
        if existe_codigo:
            conn.close()
            flash('Ya existe ese código para la ARS seleccionada', 'error')
            return redirect(url_for('facturacion_codigo_ars_editar', codigo_id=codigo_id))
        
        conn.execute('UPDATE codigo_ars SET medico_id = %s, ars_id = %s, codigo_ars = %s WHERE id = %s', 
                    (medico_id, ars_id, codigo_ars, codigo_id))
        conn.commit()
        conn.close()
        
        flash('Código ARS actualizado exitosamente', 'success')
        return redirect(url_for('facturacion_codigo_ars'))
    
    codigo = conn.execute('SELECT * FROM codigo_ars WHERE id = %s', (codigo_id,)).fetchone()
    medicos = conn.execute('SELECT id, nombre, especialidad FROM medicos WHERE activo = 1 ORDER BY nombre').fetchall()
    ars_list = conn.execute('''
        SELECT 
            a.id,
            a.nombre_ars,
            a.ncf_id_default,
            n.tipo as ncf_tipo,
            n.prefijo as ncf_prefijo
        FROM ars a
        LEFT JOIN ncf n ON a.ncf_id_default = n.id AND n.activo = 1
        WHERE a.activo = 1
        ORDER BY a.nombre_ars
    ''').fetchall()
    conn.close()
    
    return render_template('facturacion/codigo_ars_form.html', codigo=codigo, medicos=medicos, ars_list=ars_list)

@app.route('/facturacion/codigo-ars/<int:codigo_id>/eliminar', methods=['POST'])
@login_required
def facturacion_codigo_ars_eliminar(codigo_id):
    """Eliminar Código ARS (soft delete)"""
    conn = get_db_connection()
    conn.execute('UPDATE codigo_ars SET activo = 0 WHERE id = %s', (codigo_id,))
    conn.commit()
    conn.close()
    
    flash('Código ARS eliminado exitosamente', 'success')
    return redirect(url_for('facturacion_codigo_ars'))

# ========== MAESTRA DE CENTROS MÉDICOS ==========
@app.route('/facturacion/centros-medicos')
@login_required
def facturacion_centros_medicos():
    """Lista de Centros Médicos"""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Crear tablas si no existen (por si acaso)
    try:
        cursor.execute(adapt_sql_for_database('''
            CREATE TABLE IF NOT EXISTS centros_medicos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre VARCHAR(255) NOT NULL,
                direccion TEXT NOT NULL,
                rnc VARCHAR(50) NOT NULL,
                telefono VARCHAR(50),
                activo BOOLEAN DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        '''))
        cursor.execute(adapt_sql_for_database('''
            CREATE TABLE IF NOT EXISTS medico_centro (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                medico_id INTEGER NOT NULL,
                centro_id INTEGER NOT NULL,
                activo BOOLEAN DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (medico_id) REFERENCES medicos(id),
                FOREIGN KEY (centro_id) REFERENCES centros_medicos(id),
                UNIQUE(medico_id, centro_id)
            )
        '''))
        conn.commit()
    except Exception as table_error:
        print(f"⚠️ Advertencia al crear tablas: {table_error}")
    
    search = request.args.get('search', '')
    
    if search:
        search_pattern = f"%{search}%"
        centros_list = conn.execute("""
            SELECT * FROM centros_medicos 
            WHERE (nombre LIKE %s OR rnc LIKE %s) AND activo = 1
            ORDER BY nombre
        """, (search_pattern, search_pattern)).fetchall()
    else:
        centros_list = conn.execute('''
            SELECT * FROM centros_medicos 
            WHERE activo = 1
            ORDER BY nombre
        ''').fetchall()
    
    conn.close()
    return render_template('facturacion/centros_medicos.html', centros_list=centros_list, search=search)

@app.route('/facturacion/centros-medicos/nuevo', methods=['GET', 'POST'])
@login_required
def facturacion_centros_medicos_nuevo():
    """Crear Centro Médico"""
    if request.method == 'POST':
        nombre = sanitize_input(request.form['nombre'], 255)
        direccion = sanitize_input(request.form['direccion'], 500)
        rnc = sanitize_input(request.form['rnc'], 50)
        telefono = sanitize_input(request.form.get('telefono', ''), 50)

        # Validación de caracteres (integridad)
        try:
            nombre = _validate_or_raise(nombre, _RE_TEXTO_GENERAL, 'Nombre del Centro Médico', max_len=255)
            rnc = _validate_or_raise(rnc, _RE_RNC, 'RNC', max_len=50)
        except ValueError as ve:
            flash(f'❌ {str(ve)}', 'error')
            return redirect(url_for('facturacion_centros_medicos_nuevo'))
        
        if not nombre or not direccion or not rnc:
            flash('Nombre, dirección y RNC son obligatorios', 'error')
            return redirect(url_for('facturacion_centros_medicos_nuevo'))
        
        conn = get_db_connection()
        
        # Verificar si ya existe el RNC
        existe = conn.execute('SELECT id FROM centros_medicos WHERE rnc = %s AND activo = 1', (rnc,)).fetchone()
        if existe:
            conn.close()
            flash('Ya existe un centro médico con ese RNC', 'error')
            return redirect(url_for('facturacion_centros_medicos_nuevo'))
        
        conn.execute('INSERT INTO centros_medicos (nombre, direccion, rnc, telefono) VALUES (%s, %s, %s, %s)', 
                    (nombre, direccion, rnc, telefono))
        conn.commit()
        conn.close()
        
        flash('Centro Médico creado exitosamente', 'success')
        return redirect(url_for('facturacion_centros_medicos'))
    
    return render_template('facturacion/centro_medico_form.html', centro=None)

@app.route('/facturacion/centros-medicos/<int:centro_id>/editar', methods=['GET', 'POST'])
@login_required
def facturacion_centros_medicos_editar(centro_id):
    """Editar Centro Médico"""
    conn = get_db_connection()
    
    if request.method == 'POST':
        nombre = sanitize_input(request.form['nombre'], 255)
        direccion = sanitize_input(request.form['direccion'], 500)
        rnc = sanitize_input(request.form['rnc'], 50)
        telefono = sanitize_input(request.form.get('telefono', ''), 50)

        # Validación de caracteres (integridad)
        try:
            nombre = _validate_or_raise(nombre, _RE_TEXTO_GENERAL, 'Nombre del Centro Médico', max_len=255)
            rnc = _validate_or_raise(rnc, _RE_RNC, 'RNC', max_len=50)
        except ValueError as ve:
            flash(f'❌ {str(ve)}', 'error')
            return redirect(url_for('facturacion_centros_medicos_editar', centro_id=centro_id))
        
        if not nombre or not direccion or not rnc:
            flash('Nombre, dirección y RNC son obligatorios', 'error')
            return redirect(url_for('facturacion_centros_medicos_editar', centro_id=centro_id))
        
        # Verificar si ya existe el RNC en otro registro
        existe = conn.execute('SELECT id FROM centros_medicos WHERE rnc = %s AND id != %s AND activo = 1', 
                             (rnc, centro_id)).fetchone()
        if existe:
            conn.close()
            flash('Ya existe un centro médico con ese RNC', 'error')
            return redirect(url_for('facturacion_centros_medicos_editar', centro_id=centro_id))
        
        conn.execute('UPDATE centros_medicos SET nombre = %s, direccion = %s, rnc = %s, telefono = %s WHERE id = %s', 
                    (nombre, direccion, rnc, telefono, centro_id))
        conn.commit()
        conn.close()
        
        flash('Centro Médico actualizado exitosamente', 'success')
        return redirect(url_for('facturacion_centros_medicos'))
    
    centro = conn.execute('SELECT * FROM centros_medicos WHERE id = %s', (centro_id,)).fetchone()
    conn.close()
    
    return render_template('facturacion/centro_medico_form.html', centro=centro)

@app.route('/facturacion/centros-medicos/<int:centro_id>/eliminar', methods=['POST'])
@login_required
def facturacion_centros_medicos_eliminar(centro_id):
    """Eliminar Centro Médico (soft delete)"""
    conn = get_db_connection()
    conn.execute('UPDATE centros_medicos SET activo = 0 WHERE id = %s', (centro_id,))
    conn.commit()
    conn.close()
    
    flash('Centro Médico eliminado exitosamente', 'success')
    return redirect(url_for('facturacion_centros_medicos'))

# ========== MAESTRA DE CENTRO x MÉDICO ==========
@app.route('/facturacion/medico-centro')
@login_required
def facturacion_medico_centro():
    """Lista de Relación Médico-Centro"""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Crear tablas si no existen (por si acaso)
    try:
        cursor.execute(adapt_sql_for_database('''
            CREATE TABLE IF NOT EXISTS centros_medicos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre VARCHAR(255) NOT NULL,
                direccion TEXT NOT NULL,
                rnc VARCHAR(50) NOT NULL,
                telefono VARCHAR(50),
                activo BOOLEAN DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        '''))
        cursor.execute(adapt_sql_for_database('''
            CREATE TABLE IF NOT EXISTS medico_centro (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                medico_id INTEGER NOT NULL,
                centro_id INTEGER NOT NULL,
                activo BOOLEAN DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (medico_id) REFERENCES medicos(id),
                FOREIGN KEY (centro_id) REFERENCES centros_medicos(id),
                UNIQUE(medico_id, centro_id)
            )
        '''))
        conn.commit()
    except Exception as table_error:
        print(f"⚠️ Advertencia al crear tablas: {table_error}")
    
    search = request.args.get('search', '')
    
    if search:
        search_pattern = f"%{search}%"
        relaciones_list = conn.execute("""
            SELECT mc.*, m.nombre as medico_nombre, m.especialidad, c.nombre as centro_nombre 
            FROM medico_centro mc
            JOIN medicos m ON mc.medico_id = m.id
            JOIN centros_medicos c ON mc.centro_id = c.id
            WHERE (m.nombre LIKE %s OR c.nombre LIKE %s) AND mc.activo = 1
            ORDER BY mc.es_defecto DESC, m.nombre, c.nombre
        """, (search_pattern, search_pattern)).fetchall()
    else:
        relaciones_list = conn.execute('''
            SELECT mc.*, m.nombre as medico_nombre, m.especialidad, c.nombre as centro_nombre 
            FROM medico_centro mc
            JOIN medicos m ON mc.medico_id = m.id
            JOIN centros_medicos c ON mc.centro_id = c.id
            WHERE mc.activo = 1
            ORDER BY mc.es_defecto DESC, m.nombre, c.nombre
        ''').fetchall()
    
    conn.close()
    return render_template('facturacion/medico_centro.html', relaciones_list=relaciones_list, search=search)

@app.route('/facturacion/medico-centro/nuevo', methods=['GET', 'POST'])
@login_required
def facturacion_medico_centro_nuevo():
    """Crear Relación Médico-Centro"""
    conn = get_db_connection()
    
    if request.method == 'POST':
        medico_id = request.form.get('medico_id')
        centro_id = request.form.get('centro_id')
        es_defecto = 1 if request.form.get('es_defecto') == '1' else 0
        
        if not medico_id or not centro_id:
            flash('Debe seleccionar médico y centro médico', 'error')
            return redirect(url_for('facturacion_medico_centro_nuevo'))
        
        # Verificar si ya existe la relación
        existe = conn.execute('SELECT id FROM medico_centro WHERE medico_id = %s AND centro_id = %s AND activo = 1', 
                             (medico_id, centro_id)).fetchone()
        if existe:
            conn.close()
            flash('Ya existe esa relación entre el médico y el centro médico', 'error')
            return redirect(url_for('facturacion_medico_centro_nuevo'))
        
        # Si se marca como defecto, desmarcar otros centros de ese médico
        if es_defecto == 1:
            conn.execute('UPDATE medico_centro SET es_defecto = 0 WHERE medico_id = %s', (medico_id,))
        
        conn.execute('INSERT INTO medico_centro (medico_id, centro_id, es_defecto) VALUES (%s, %s, %s)', 
                    (medico_id, centro_id, es_defecto))
        conn.commit()
        conn.close()
        
        mensaje = 'Relación Médico-Centro creada exitosamente'
        if es_defecto == 1:
            mensaje += ' (marcada como centro por defecto)'
        flash(mensaje, 'success')
        return redirect(url_for('facturacion_medico_centro'))
    
    # Obtener listas para los select
    medicos = conn.execute('SELECT id, nombre, especialidad FROM medicos WHERE activo = 1 ORDER BY nombre').fetchall()
    centros = conn.execute('SELECT id, nombre FROM centros_medicos WHERE activo = 1 ORDER BY nombre').fetchall()
    conn.close()
    
    return render_template('facturacion/medico_centro_form.html', relacion=None, medicos=medicos, centros=centros)

@app.route('/facturacion/medico-centro/<int:relacion_id>/eliminar', methods=['POST'])
@login_required
def facturacion_medico_centro_eliminar(relacion_id):
    """Eliminar Relación Médico-Centro (soft delete)"""
    conn = get_db_connection()
    conn.execute('UPDATE medico_centro SET activo = 0 WHERE id = %s', (relacion_id,))
    conn.commit()
    conn.close()
    
    flash('Relación eliminada exitosamente', 'success')
    return redirect(url_for('facturacion_medico_centro'))

# ========== MAESTRA DE TIPOS DE SERVICIOS ==========
@app.route('/facturacion/servicios')
@login_required
def facturacion_servicios():
    """Lista de Tipos de Servicios"""
    search = request.args.get('search', '')
    conn = get_db_connection()
    
    if search:
        servicios_list = conn.execute(
            'SELECT * FROM tipos_servicios WHERE descripcion LIKE %s AND activo = 1 ORDER BY descripcion',
            (f'%{search}%',)
        ).fetchall()
    else:
        servicios_list = conn.execute('SELECT * FROM tipos_servicios WHERE activo = 1 ORDER BY descripcion').fetchall()
    
    conn.close()
    return render_template('facturacion/servicios.html', servicios_list=servicios_list, search=search)

@app.route('/facturacion/servicios/nuevo', methods=['GET', 'POST'])
@login_required
def facturacion_servicios_nuevo():
    """Crear nuevo Tipo de Servicio"""
    if request.method == 'POST':
        descripcion = sanitize_input(request.form['descripcion'], 200)
        precio_base = request.form.get('precio_base', 0)
        
        if not descripcion:
            flash('La descripción es obligatoria', 'error')
            return redirect(url_for('facturacion_servicios_nuevo'))
        
        try:
            precio_base = float(precio_base) if precio_base else 0
        except ValueError:
            precio_base = 0
        
        conn = get_db_connection()
        conn.execute('INSERT INTO tipos_servicios (descripcion, precio_base) VALUES (%s, %s)', 
                    (descripcion, precio_base))
        conn.commit()
        conn.close()
        
        flash('Tipo de servicio creado exitosamente', 'success')
        return redirect(url_for('facturacion_servicios'))
    
    return render_template('facturacion/servicios_form.html', servicio=None)

@app.route('/facturacion/servicios/<int:servicio_id>/editar', methods=['GET', 'POST'])
@login_required
def facturacion_servicios_editar(servicio_id):
    """Editar Tipo de Servicio"""
    conn = get_db_connection()
    
    if request.method == 'POST':
        descripcion = sanitize_input(request.form['descripcion'], 200)
        precio_base = request.form.get('precio_base', 0)
        
        if not descripcion:
            flash('La descripción es obligatoria', 'error')
            return redirect(url_for('facturacion_servicios_editar', servicio_id=servicio_id))
        
        try:
            precio_base = float(precio_base) if precio_base else 0
        except ValueError:
            precio_base = 0
        
        conn.execute('UPDATE tipos_servicios SET descripcion = %s, precio_base = %s WHERE id = %s', 
                    (descripcion, precio_base, servicio_id))
        conn.commit()
        conn.close()
        
        flash('Tipo de servicio actualizado exitosamente', 'success')
        return redirect(url_for('facturacion_servicios'))
    
    servicio = conn.execute('SELECT * FROM tipos_servicios WHERE id = %s', (servicio_id,)).fetchone()
    conn.close()
    
    return render_template('facturacion/servicios_form.html', servicio=servicio)

@app.route('/facturacion/servicios/<int:servicio_id>/eliminar', methods=['POST'])
@login_required
def facturacion_servicios_eliminar(servicio_id):
    """Eliminar Tipo de Servicio (soft delete)"""
    conn = get_db_connection()
    conn.execute('UPDATE tipos_servicios SET activo = 0 WHERE id = %s', (servicio_id,))
    conn.commit()
    conn.close()
    
    flash('Tipo de servicio eliminado exitosamente', 'success')
    return redirect(url_for('facturacion_servicios'))

# ========== MAESTRA DE PACIENTES ==========
@app.route('/facturacion/pacientes')
@login_required
def facturacion_pacientes():
    """Lista de Pacientes Únicos"""
    search = request.args.get('search', '')
    similitud = request.args.get('similitud') in ('1', 'true', 'True', 'on', 'yes', 'si')
    umbral_similitud = 80
    conn = get_db_connection()
    
    if search:
        pacientes_list = conn.execute('''
            SELECT p.*, a.nombre_ars,
                   (SELECT COUNT(*) FROM facturas_detalle fd WHERE fd.paciente_id = p.id) as total_registros
            FROM pacientes p
            LEFT JOIN ars a ON p.ars_id = a.id
            WHERE (p.nss LIKE %s OR p.nombre LIKE %s) AND p.activo = 1
            ORDER BY p.nombre
        ''', (f'%{search}%', f'%{search}%')).fetchall()
    else:
        pacientes_list = conn.execute('''
            SELECT p.*, a.nombre_ars,
                   (SELECT COUNT(*) FROM facturas_detalle fd WHERE fd.paciente_id = p.id) as total_registros
            FROM pacientes p
            LEFT JOIN ars a ON p.ars_id = a.id
            WHERE p.activo = 1
            ORDER BY p.nombre
        ''').fetchall()
    
    conn.close()

    # Filtro opcional: pacientes con similitud >= 80% (NSS + NOMBRE)
    # Nota: se aplica sobre el resultado actual (respetando la búsqueda).
    pacientes_out = [dict(p) for p in pacientes_list] if pacientes_list else []
    total_base = len(pacientes_out)
    total_similares = None

    if similitud and pacientes_out:
        from difflib import SequenceMatcher
        import re
        import unicodedata

        def _strip_accents(s: str) -> str:
            return ''.join(
                c for c in unicodedata.normalize('NFKD', s)
                if not unicodedata.combining(c)
            )

        def _norm_nss(v) -> str:
            s = '' if v is None else str(v)
            return re.sub(r'[^0-9]', '', s)

        def _norm_nombre(v) -> str:
            s = '' if v is None else str(v)
            s = _strip_accents(s).upper()
            # mantener letras/espacios
            s = re.sub(r'[^A-Z\s]', ' ', s)
            s = re.sub(r'\s+', ' ', s).strip()
            return s

        def _combo(p) -> str:
            return f"{p['_nss_norm']} {p['_nombre_norm']}".strip()

        # Pre-normalización
        for p in pacientes_out:
            p['_nss_norm'] = _norm_nss(p.get('nss'))
            p['_nombre_norm'] = _norm_nombre(p.get('nombre'))
            p['_combo'] = _combo(p)

        # Buckets para evitar O(n^2) full
        buckets = {}
        for idx, p in enumerate(pacientes_out):
            nss = p['_nss_norm']
            nom = p['_nombre_norm']
            keys = set()
            if nss:
                keys.add(f"nss6:{nss[:6]}")
                keys.add(f"nss4:{nss[-4:]}")
            if nom:
                keys.add(f"nom3:{nom[:3]}")
                # primer token
                first = nom.split(' ', 1)[0]
                if first:
                    keys.add(f"tok:{first[:5]}")
            for k in keys:
                buckets.setdefault(k, []).append(idx)

        compared = set()
        best = {}  # idx -> (score, other_idx)

        def _score(a: str, b: str) -> int:
            if not a or not b:
                return 0
            return int(round(SequenceMatcher(None, a, b).ratio() * 100))

        # Comparar dentro de buckets (limitando buckets enormes)
        for _, idxs in buckets.items():
            if len(idxs) < 2:
                continue
            # Si el bucket es demasiado grande, saltar para evitar degradación
            if len(idxs) > 400:
                continue
            for i_pos in range(len(idxs) - 1):
                i = idxs[i_pos]
                for j_pos in range(i_pos + 1, len(idxs)):
                    j = idxs[j_pos]
                    a, b = (i, j) if i < j else (j, i)
                    pair = (a, b)
                    if pair in compared:
                        continue
                    compared.add(pair)
                    s = _score(pacientes_out[i]['_combo'], pacientes_out[j]['_combo'])
                    if s >= umbral_similitud:
                        if (i not in best) or (s > best[i][0]):
                            best[i] = (s, j)
                        if (j not in best) or (s > best[j][0]):
                            best[j] = (s, i)

        # Anotar y filtrar salida
        filtrados = []
        for idx, p in enumerate(pacientes_out):
            if idx in best:
                s, other_idx = best[idx]
                other = pacientes_out[other_idx]
                p['similitud_score'] = s
                p['similitud_con_id'] = other.get('id')
                p['similitud_con_nss'] = other.get('nss')
                p['similitud_con_nombre'] = other.get('nombre')
                p['similitud_con_ars'] = other.get('nombre_ars')
                filtrados.append(p)
        pacientes_out = sorted(filtrados, key=lambda x: (-int(x.get('similitud_score', 0)), str(x.get('nombre', ''))))
        total_similares = len(pacientes_out)

    return render_template(
        'facturacion/pacientes.html',
        pacientes_list=pacientes_out,
        search=search,
        similitud=similitud,
        umbral_similitud=umbral_similitud,
        total_base=total_base,
        total_similares=total_similares
    )

@app.route('/facturacion/pacientes/excel')
@login_required
def facturacion_pacientes_excel():
    """Descargar lista de pacientes en Excel"""
    from datetime import datetime
    
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment
        from io import BytesIO
        
        search = request.args.get('search', '')
        conn = get_db_connection()
        
        # Obtener pacientes con los mismos filtros que la vista
        if search:
            pacientes_list = conn.execute('''
                SELECT p.*, a.nombre_ars,
                       (SELECT COUNT(*) FROM facturas_detalle fd WHERE fd.paciente_id = p.id) as total_registros
                FROM pacientes p
                LEFT JOIN ars a ON p.ars_id = a.id
                WHERE (p.nss LIKE %s OR p.nombre LIKE %s) AND p.activo = 1
                ORDER BY p.nombre
            ''', (f'%{search}%', f'%{search}%')).fetchall()
        else:
            pacientes_list = conn.execute('''
                SELECT p.*, a.nombre_ars,
                       (SELECT COUNT(*) FROM facturas_detalle fd WHERE fd.paciente_id = p.id) as total_registros
                FROM pacientes p
                LEFT JOIN ars a ON p.ars_id = a.id
                WHERE p.activo = 1
                ORDER BY p.nombre
            ''').fetchall()
        
        conn.close()
        
        # Crear workbook
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Pacientes"
        
        # Estilos
        header_fill = PatternFill(start_color="AB9B9F", end_color="AB9B9F", fill_type="solid")
        header_font = Font(bold=True, color="FFFFFF", size=12)
        
        # Encabezados
        headers = ['ID', 'NSS', 'Nombre', 'ARS', 'Total Registros']
        ws.append(headers)
        
        # Aplicar estilos a encabezados
        for col_num, header in enumerate(headers, 1):
            cell = ws.cell(row=1, column=col_num)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal='center', vertical='center')
        
        # Agregar datos
        for paciente in pacientes_list:
            ws.append([
                paciente['id'],
                paciente['nss'],
                paciente['nombre'],
                paciente['nombre_ars'] if paciente['nombre_ars'] else 'Sin ARS',
                paciente['total_registros']
            ])
        
        # Ajustar ancho de columnas
        ws.column_dimensions['A'].width = 8
        ws.column_dimensions['B'].width = 20
        ws.column_dimensions['C'].width = 35
        ws.column_dimensions['D'].width = 25
        ws.column_dimensions['E'].width = 18
        
        # Guardar en BytesIO
        buffer = BytesIO()
        wb.save(buffer)
        buffer.seek(0)
        
        # Nombre del archivo
        filename = f"pacientes_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
        
        return send_file(
            buffer,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            as_attachment=True,
            download_name=filename
        )
        
    except ImportError:
        flash('⚠️ openpyxl no está instalado. Instala con: pip install openpyxl', 'error')
        return redirect(url_for('facturacion_pacientes'))
    except Exception as e:
        print(f"Error al generar Excel: {e}")
        flash(f'Error al generar Excel: {str(e)}', 'error')
        return redirect(url_for('facturacion_pacientes'))

# ========== MAESTRA DE NCF ==========
@app.route('/facturacion/ncf')
@login_required
def facturacion_ncf():
    """Lista de NCF"""
    search = request.args.get('search', '')
    conn = get_db_connection()
    
    if search:
        ncf_list = conn.execute(
            'SELECT * FROM ncf WHERE (tipo LIKE %s OR prefijo LIKE %s) AND activo = 1 ORDER BY tipo',
            (f'%{search}%', f'%{search}%')
        ).fetchall()
    else:
        ncf_list = conn.execute('SELECT * FROM ncf WHERE activo = 1 ORDER BY tipo').fetchall()
    
    # Mapa de uso en facturas (para bloquear eliminación en UI)
    usados_rows = conn.execute('SELECT ncf_id, COUNT(*) as total FROM facturas GROUP BY ncf_id').fetchall()
    ncf_usados = {row['ncf_id']: row['total'] for row in usados_rows} if usados_rows else {}

    # Calcular el próximo número para cada registro
    ncf_with_proximo = []
    for ncf in ncf_list:
        ncf_dict = dict(ncf)
        ncf_dict['proximo_numero'] = ncf_dict['ultimo_numero'] + 1
        ncf_dict['facturas_asignadas'] = int(ncf_usados.get(ncf_dict['id'], 0) or 0)
        ncf_with_proximo.append(ncf_dict)
    
    conn.close()
    return render_template('facturacion/ncf.html', ncf_list=ncf_with_proximo, search=search)

@app.route('/facturacion/ncf/nuevo', methods=['GET', 'POST'])
@login_required
def facturacion_ncf_nuevo():
    """Crear nuevo NCF"""
    if request.method == 'POST':
        tipo = sanitize_input(request.form['tipo'], 100)
        prefijo = sanitize_input(request.form['prefijo'], 10)
        tamaño = request.form.get('tamaño', 0)
        ultimo_numero = request.form.get('ultimo_numero', 0)
        fecha_fin = request.form.get('fecha_fin', '').strip()
        
        # Convertir fecha_fin de dd/mm/yyyy a yyyy-mm-dd si tiene valor
        fecha_fin_db = None
        if fecha_fin:
            try:
                # Intentar parsear dd/mm/yyyy
                from datetime import datetime
                fecha_obj = datetime.strptime(fecha_fin, '%d/%m/%Y')
                fecha_fin_db = fecha_obj.strftime('%Y-%m-%d')
            except:
                # Si falla, intentar yyyy-mm-dd (por si viene de formato antiguo)
                try:
                    fecha_obj = datetime.strptime(fecha_fin, '%Y-%m-%d')
                    fecha_fin_db = fecha_fin
                except:
                    flash('Formato de fecha inválido. Use dd/mm/yyyy (ejemplo: 31/12/2026)', 'error')
                    return redirect(url_for('facturacion_ncf_nuevo'))
        
        if not tipo or not prefijo or not tamaño:
            flash('Los campos Tipo, Prefijo y Tamaño son obligatorios', 'error')
            return redirect(url_for('facturacion_ncf_nuevo'))
        
        try:
            tamaño = int(tamaño)
            ultimo_numero = int(ultimo_numero) if ultimo_numero else 0
        except ValueError:
            flash('Tamaño y Último Número deben ser números enteros', 'error')
            return redirect(url_for('facturacion_ncf_nuevo'))
        
        conn = get_db_connection()
        conn.execute('INSERT INTO ncf (tipo, prefijo, tamaño, ultimo_numero, fecha_fin) VALUES (%s, %s, %s, %s, %s)', 
                    (tipo, prefijo, tamaño, ultimo_numero, fecha_fin_db))
        conn.commit()
        conn.close()
        
        flash('NCF creado exitosamente', 'success')
        return redirect(url_for('facturacion_ncf'))
    
    return render_template('facturacion/ncf_form.html', ncf=None)

@app.route('/facturacion/ncf/<int:ncf_id>/editar', methods=['GET', 'POST'])
@login_required
def facturacion_ncf_editar(ncf_id):
    """Editar NCF"""
    conn = get_db_connection()
    
    if request.method == 'POST':
        tipo = sanitize_input(request.form['tipo'], 100)
        prefijo = sanitize_input(request.form['prefijo'], 10)
        tamaño = request.form.get('tamaño', 0)
        ultimo_numero = request.form.get('ultimo_numero', 0)
        fecha_fin = request.form.get('fecha_fin', '').strip()
        
        # Convertir fecha_fin de dd/mm/yyyy a yyyy-mm-dd si tiene valor
        fecha_fin_db = None
        if fecha_fin:
            try:
                # Intentar parsear dd/mm/yyyy
                from datetime import datetime
                fecha_obj = datetime.strptime(fecha_fin, '%d/%m/%Y')
                fecha_fin_db = fecha_obj.strftime('%Y-%m-%d')
            except:
                # Si falla, intentar yyyy-mm-dd (por si viene de formato antiguo)
                try:
                    fecha_obj = datetime.strptime(fecha_fin, '%Y-%m-%d')
                    fecha_fin_db = fecha_fin
                except:
                    flash('Formato de fecha inválido. Use dd/mm/yyyy (ejemplo: 31/12/2026)', 'error')
                    return redirect(url_for('facturacion_ncf_editar', ncf_id=ncf_id))
        
        if not tipo or not prefijo or not tamaño:
            flash('Los campos Tipo, Prefijo y Tamaño son obligatorios', 'error')
            return redirect(url_for('facturacion_ncf_editar', ncf_id=ncf_id))
        
        try:
            tamaño = int(tamaño)
            ultimo_numero = int(ultimo_numero) if ultimo_numero else 0
        except ValueError:
            flash('Tamaño y Último Número deben ser números enteros', 'error')
            return redirect(url_for('facturacion_ncf_editar', ncf_id=ncf_id))
        
        conn.execute('UPDATE ncf SET tipo = %s, prefijo = %s, tamaño = %s, ultimo_numero = %s, fecha_fin = %s WHERE id = %s', 
                    (tipo, prefijo, tamaño, ultimo_numero, fecha_fin_db, ncf_id))
        conn.commit()
        conn.close()
        
        flash('NCF actualizado exitosamente', 'success')
        return redirect(url_for('facturacion_ncf'))
    
    ncf = conn.execute('SELECT * FROM ncf WHERE id = %s', (ncf_id,)).fetchone()
    conn.close()
    
    return render_template('facturacion/ncf_form.html', ncf=ncf)

@app.route('/facturacion/ncf/<int:ncf_id>/eliminar', methods=['POST'])
@login_required
def facturacion_ncf_eliminar(ncf_id):
    """Eliminar NCF (soft delete)"""
    conn = get_db_connection()
    try:
        # No permitir eliminar si ya está asignado a alguna factura
        uso = conn.execute(
            'SELECT COUNT(*) as total FROM facturas WHERE ncf_id = %s',
            (ncf_id,)
        ).fetchone()
        total_uso = uso['total'] if uso and 'total' in uso else 0
        if total_uso and int(total_uso) > 0:
            flash(f'❌ No se puede eliminar este NCF porque ya está asignado a {total_uso} factura(s).', 'error')
            return redirect(url_for('facturacion_ncf'))

        conn.execute('UPDATE ncf SET activo = 0 WHERE id = %s', (ncf_id,))
        conn.commit()
        flash('NCF eliminado exitosamente', 'success')
        return redirect(url_for('facturacion_ncf'))
    finally:
        conn.close()

# ========== PACIENTES A FACTURAR ==========
@app.route('/facturacion/pacientes-pendientes')
@login_required
def facturacion_pacientes_pendientes():
    """Lista de pacientes pendientes/facturados - Estado de Facturación"""
    # Obtener filtros opcionales
    medico_id = request.args.get('medico_id', type=int)
    ars_id = request.args.get('ars_id', type=int)
    estado = normalizar_estado_facturacion(request.args.get('estado', default='pendiente'))
    hay_filtros_aplicados = any([
        request.args.get('estado'),
        request.args.get('medico_id'),
        request.args.get('ars_id'),
    ])

    # IDs recién agregados (para resaltar 1 sola vez)
    highlight_ids = session.pop('highlight_pendientes_ids', [])
    if highlight_ids is None:
        highlight_ids = []
    # Link disponible si hay registros recientes (PDF constancia)
    tiene_recientes = bool(session.get('ultimos_pacientes_agregados', []))
    resumen_carga = session.pop('resumen_carga_pendientes', None)

    conn = get_db_connection()

    pendientes, estado = consultar_pacientes_facturacion(
        conn,
        estado,
        medico_id=medico_id,
        ars_id=ars_id,
        user_email=current_user.email,
        filtrar_por_usuario=(current_user.perfil == 'Registro de Facturas'),
    )

    # Obtener listas para los filtros
    # Filtrar médicos según el perfil del usuario
    if current_user.perfil == 'Registro de Facturas':
        # Solo mostrar el médico con el mismo email del usuario
        medicos = conn.execute('SELECT * FROM medicos WHERE activo = 1 AND email = %s ORDER BY nombre', (current_user.email,)).fetchall()
    else:
        # Administrador: mostrar todos los médicos
        medicos = conn.execute('SELECT * FROM medicos WHERE activo = 1 ORDER BY nombre').fetchall()
    
    ars_list = conn.execute('SELECT * FROM ars WHERE activo = 1 ORDER BY nombre_ars').fetchall()
    
    # Obtener nombres seleccionados para mostrar en el template
    medico_seleccionado = None
    ars_seleccionada = None
    
    if medico_id:
        medico = conn.execute('SELECT nombre FROM medicos WHERE id = %s', (medico_id,)).fetchone()
        if medico:
            medico_seleccionado = medico['nombre']
    
    if ars_id:
        ars = conn.execute('SELECT nombre_ars FROM ars WHERE id = %s', (ars_id,)).fetchone()
        if ars:
            ars_seleccionada = ars['nombre_ars']
    
    conn.close()
    
    return render_template('facturacion/pacientes_pendientes.html', 
                         pendientes=pendientes,
                         medicos=medicos,
                         ars_list=ars_list,
                         medico_id_filtro=medico_id,
                         ars_id_filtro=ars_id,
                         estado_filtro=estado,
                         hay_filtros_aplicados=hay_filtros_aplicados,
                         medico_seleccionado=medico_seleccionado,
                         ars_seleccionada=ars_seleccionada,
                         highlight_ids=highlight_ids,
                         tiene_recientes=tiene_recientes,
                         resumen_carga=resumen_carga)

@app.route('/facturacion/pacientes-pendientes/pdf')
@login_required
def facturacion_pacientes_pendientes_pdf():
    """Generar PDF de pacientes pendientes/facturados con filtros opcionales"""
    if not REPORTLAB_AVAILABLE:
        flash('ReportLab no está instalado. Instalar con: pip install reportlab', 'error')
        return redirect(url_for('facturacion_pacientes_pendientes'))
    
    # Obtener filtros opcionales
    medico_id = request.args.get('medico_id', type=int)
    ars_id = request.args.get('ars_id', type=int)
    estado = normalizar_estado_facturacion(request.args.get('estado', default='pendiente'))

    conn = get_db_connection()

    pendientes, estado = consultar_pacientes_facturacion(
        conn,
        estado,
        medico_id=medico_id,
        ars_id=ars_id,
        user_email=current_user.email,
        filtrar_por_usuario=(current_user.perfil == 'Registro de Facturas'),
    )

    # Obtener nombres para el encabezado si hay filtros
    medico_nombre = None
    ars_nombre = None
    
    if medico_id:
        medico = conn.execute('SELECT nombre FROM medicos WHERE id = %s', (medico_id,)).fetchone()
        if medico:
            medico_nombre = medico['nombre']
    
    if ars_id:
        ars = conn.execute('SELECT nombre_ars FROM ars WHERE id = %s', (ars_id,)).fetchone()
        if ars:
            ars_nombre = ars['nombre_ars']
    
    conn.close()
    
    # Crear PDF en memoria
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=letter, rightMargin=30, leftMargin=30, topMargin=30, bottomMargin=18)
    
    # Contenedor de elementos
    elements = []
    
    # Estilos
    styles = getSampleStyleSheet()
    
    # Título
    title_style = ParagraphStyle(
        'CustomTitle',
        parent=styles['Heading1'],
        fontSize=18,
        textColor=colors.HexColor('#CEB0B7'),
        spaceAfter=10,
        alignment=TA_CENTER,
        fontName='Helvetica-Bold'
    )
    
    subtitle_style = ParagraphStyle(
        'CustomSubtitle',
        parent=styles['Normal'],
        fontSize=12,
        textColor=colors.HexColor('#ACACAD'),
        spaceAfter=20,
        alignment=TA_CENTER
    )
    
    # Agregar encabezado
    elements.append(Paragraph("Dra. Shirley Ramírez", title_style))
    elements.append(Paragraph("Ginecóloga y Obstetra", subtitle_style))
    elements.append(Spacer(1, 12))
    
    # Título del documento
    doc_title = ParagraphStyle(
        'DocTitle',
        parent=styles['Heading2'],
        fontSize=14,
        textColor=colors.HexColor('#282828'),
        spaceAfter=10,
        alignment=TA_CENTER,
        fontName='Helvetica-Bold'
    )
    # Título dinámico según el estado
    titulo_documento = "PACIENTES PENDIENTES DE FACTURACIÓN" if estado == 'pendiente' else "PACIENTES FACTURADOS"
    elements.append(Paragraph(titulo_documento, doc_title))
    elements.append(Paragraph(f"Fecha de generación: {datetime.now().strftime('%d/%m/%Y %H:%M')}", subtitle_style))
    
    # Mostrar filtros en el encabezado si están activos
    if medico_nombre or ars_nombre:
        filter_style = ParagraphStyle(
            'FilterInfo',
            parent=styles['Normal'],
            fontSize=11,
            textColor=colors.HexColor('#CEB0B7'),
            spaceAfter=10,
            alignment=TA_CENTER,
            fontName='Helvetica-Bold'
        )
        if medico_nombre:
            elements.append(Paragraph(f"<b>Médico:</b> {medico_nombre}", filter_style))
        if ars_nombre:
            elements.append(Paragraph(f"<b>ARS:</b> {ars_nombre}", filter_style))
    
    elements.append(Spacer(1, 20))
    
    if pendientes:
        # Determinar columnas según filtros
        # Sin filtros: Incluir Médico y ARS en cada línea
        # Con filtros: Excluir las columnas filtradas
        
        if not medico_nombre and not ars_nombre:
            # SIN FILTROS: Mostrar Médico y ARS en cada línea
            data = [['No.', 'NSS', 'Nombre', 'Fecha', 'Servicio', 'Monto', 'Médico', 'ARS']]
            col_widths = [0.5*inch, 1.1*inch, 1.5*inch, 0.8*inch, 1.6*inch, 0.9*inch, 1.2*inch, 1*inch]
            
            total = 0
            for idx, p in enumerate(pendientes, 1):
                data.append([
                    str(idx),
                    str(p['nss']),
                    str(p['nombre_paciente'])[:22],
                    formato_fecha_pdf(p['fecha_servicio']),
                    str(p['descripcion_servicio'])[:25],
                    f"{p['monto']:,.2f}",
                    str(p['medico_nombre'])[:18],
                    str(p['nombre_ars'])[:15]
                ])
                total += p['monto']
            
            # Agregar fila de total
            data.append(['', '', '', '', 'TOTAL:', f"{total:,.2f}", '', ''])
            total_col = 5
            
        elif medico_nombre and not ars_nombre:
            # FILTRO DE MÉDICO: No mostrar Médico en líneas, sí mostrar ARS
            data = [['No.', 'NSS', 'Nombre', 'Fecha', 'Servicio', 'Monto', 'ARS']]
            col_widths = [0.5*inch, 1.2*inch, 1.8*inch, 0.9*inch, 2*inch, 1*inch, 1.2*inch]
            
            total = 0
            for idx, p in enumerate(pendientes, 1):
                data.append([
                    str(idx),
                    str(p['nss']),
                    str(p['nombre_paciente'])[:25],
                    formato_fecha_pdf(p['fecha_servicio']),
                    str(p['descripcion_servicio'])[:30],
                    f"{p['monto']:,.2f}",
                    str(p['nombre_ars'])[:18]
                ])
                total += p['monto']
            
            data.append(['', '', '', '', 'TOTAL:', f"{total:,.2f}", ''])
            total_col = 5
            
        elif not medico_nombre and ars_nombre:
            # FILTRO DE ARS: No mostrar ARS en líneas, sí mostrar Médico
            data = [['No.', 'NSS', 'Nombre', 'Fecha', 'Servicio', 'Monto', 'Médico']]
            col_widths = [0.5*inch, 1.2*inch, 1.8*inch, 0.9*inch, 2*inch, 1*inch, 1.5*inch]
            
            total = 0
            for idx, p in enumerate(pendientes, 1):
                data.append([
                    str(idx),
                    str(p['nss']),
                    str(p['nombre_paciente'])[:25],
                    formato_fecha_pdf(p['fecha_servicio']),
                    str(p['descripcion_servicio'])[:30],
                    f"{p['monto']:,.2f}",
                    str(p['medico_nombre'])[:22]
                ])
                total += p['monto']
            
            data.append(['', '', '', '', 'TOTAL:', f"{total:,.2f}", ''])
            total_col = 5
            
        else:
            # AMBOS FILTROS: No mostrar ni Médico ni ARS en líneas
            data = [['No.', 'NSS', 'Nombre', 'Fecha', 'Servicio', 'Monto']]
            col_widths = [0.6*inch, 1.5*inch, 2.2*inch, 1*inch, 2.5*inch, 1.2*inch]
            
            total = 0
            for idx, p in enumerate(pendientes, 1):
                data.append([
                    str(idx),
                    str(p['nss']),
                    str(p['nombre_paciente'])[:30],
                    formato_fecha_pdf(p['fecha_servicio']),
                    str(p['descripcion_servicio'])[:35],
                    f"{p['monto']:,.2f}"
                ])
                total += p['monto']
            
            data.append(['', '', '', '', 'TOTAL:', f"{total:,.2f}"])
            total_col = 5
        
        # Crear tabla con estilos
        t = Table(data, colWidths=col_widths)
        
        t.setStyle(TableStyle([
            # Encabezado
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#CEB0B7')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, 0), 9),
            ('BOTTOMPADDING', (0, 0), (-1, 0), 8),
            
            # Datos
            ('BACKGROUND', (0, 1), (-1, -2), colors.white),
            ('TEXTCOLOR', (0, 1), (-1, -2), colors.HexColor('#282828')),
            ('ALIGN', (0, 1), (0, -1), 'CENTER'),  # No. centrado
            ('ALIGN', (5, 1), (5, -1), 'RIGHT'),    # Monto alineado a derecha
            ('FONTNAME', (0, 1), (-1, -1), 'Helvetica'),
            ('FONTSIZE', (0, 1), (-1, -1), 8),
            ('ROWBACKGROUNDS', (0, 1), (-1, -2), [colors.white, colors.HexColor('#F2E2E6')]),
            
            # Total
            ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#ACACAD')),
            ('TEXTCOLOR', (0, -1), (-1, -1), colors.whitesmoke),
            ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
            ('FONTSIZE', (0, -1), (-1, -1), 10),
            ('ALIGN', (4, -1), (5, -1), 'RIGHT'),
            
            # Bordes
            ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#ACACAD')),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 1), (-1, -1), 6),
            ('BOTTOMPADDING', (0, 1), (-1, -1), 6),
        ]))
        
        elements.append(t)
        elements.append(Spacer(1, 20))
        
        # Información adicional
        info_style = ParagraphStyle(
            'Info',
            parent=styles['Normal'],
            fontSize=9,
            textColor=colors.HexColor('#666666'),
            alignment=TA_LEFT
        )
        elements.append(Paragraph(f"<b>Total de pacientes:</b> {len(pendientes)}", info_style))
        elements.append(Paragraph(f"<b>Monto total pendiente:</b> {total:,.2f}", info_style))
    else:
        elements.append(Paragraph("No hay pacientes pendientes de facturación.", subtitle_style))
    
    # Pie de página
    elements.append(Spacer(1, 30))
    footer_style = ParagraphStyle(
        'Footer',
        parent=styles['Normal'],
        fontSize=8,
        textColor=colors.HexColor('#999999'),
        alignment=TA_CENTER
    )
    elements.append(Paragraph("Este documento es una constancia de los pacientes pendientes de facturación.", footer_style))
    elements.append(Paragraph("Dra. Shirley Ramírez - Ginecóloga y Obstetra", footer_style))
    
    # Construir PDF
    doc.build(elements)
    
    # Obtener PDF del buffer
    buffer.seek(0)
    
    return send_file(
        buffer,
        mimetype='application/pdf',
        as_attachment=True,
        download_name=f'pacientes_pendientes_{datetime.now().strftime("%Y%m%d_%H%M%S")}.pdf'
    )

@app.route('/facturacion/pacientes-agregados/pdf')
@login_required
def facturacion_pacientes_agregados_pdf():
    """Generar PDF de los pacientes recién agregados"""
    if not REPORTLAB_AVAILABLE:
        flash('ReportLab no está instalado. Instalar con: pip install reportlab', 'error')
        return redirect(url_for('facturacion_pacientes_pendientes'))
    
    # Obtener los IDs de la sesión
    ids_agregados = session.get('ultimos_pacientes_agregados', [])
    
    if not ids_agregados:
        flash('No hay registros recientes para generar PDF', 'warning')
        return redirect(url_for('facturacion_pacientes_pendientes'))
    
    # Copiar los IDs para poder limpiar la sesión pero mantener la referencia
    ids_temp = ids_agregados.copy()
    # Limpiar la sesión
    session.pop('ultimos_pacientes_agregados', None)
    
    # Obtener los registros de la base de datos
    conn = get_db_connection()
    placeholders = ','.join(['%s' for _ in ids_agregados])
    pendientes = conn.execute(f'''
        SELECT fd.*, m.nombre as medico_nombre, m.email as medico_email, m.especialidad as medico_especialidad, 
               a.nombre_ars, COALESCE(p.nombre, fd.nombre_paciente) as paciente_nombre_completo
        FROM facturas_detalle fd
        LEFT JOIN medicos m ON fd.medico_consulta = m.id
        JOIN ars a ON fd.ars_id = a.id
        LEFT JOIN pacientes p ON fd.paciente_id = p.id
        WHERE fd.id IN ({placeholders})
        ORDER BY fd.id DESC
    ''', ids_agregados).fetchall()
    
    if not pendientes:
        conn.close()
        flash('No se encontraron los registros', 'error')
        return redirect(url_for('facturacion_pacientes_pendientes'))
    
    # Obtener datos del médico ANTES de cerrar la conexión
    medico_consulta_id = pendientes[0]['medico_consulta']
    medico_nombre = pendientes[0]['medico_nombre']
    medico_email = pendientes[0]['medico_email']
    medico_especialidad = pendientes[0]['medico_especialidad']
    
    # Cerrar conexión aquí, ya tenemos todos los datos
    conn.close()
    
    # Crear PDF en memoria
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=letter, rightMargin=30, leftMargin=30, topMargin=30, bottomMargin=18)
    
    # Contenedor de elementos
    elements = []
    
    # Estilos
    styles = getSampleStyleSheet()
    
    # Título
    title_style = ParagraphStyle(
        'CustomTitle',
        parent=styles['Heading1'],
        fontSize=18,
        textColor=colors.HexColor('#CEB0B7'),
        spaceAfter=10,
        alignment=TA_CENTER,
        fontName='Helvetica-Bold'
    )
    
    subtitle_style = ParagraphStyle(
        'CustomSubtitle',
        parent=styles['Normal'],
        fontSize=12,
        textColor=colors.HexColor('#ACACAD'),
        spaceAfter=20,
        alignment=TA_CENTER
    )
    
    # Agregar encabezado con el nombre del médico seleccionado
    elements.append(Paragraph(medico_nombre, title_style))
    elements.append(Paragraph(medico_especialidad, subtitle_style))
    elements.append(Spacer(1, 12))
    
    # Título del documento
    doc_title = ParagraphStyle(
        'DocTitle',
        parent=styles['Heading2'],
        fontSize=14,
        textColor=colors.HexColor('#282828'),
        spaceAfter=10,
        alignment=TA_CENTER,
        fontName='Helvetica-Bold'
    )
    elements.append(Paragraph("CONSTANCIA - PACIENTES AGREGADOS", doc_title))
    elements.append(Paragraph(f"Fecha: {datetime.now().strftime('%d/%m/%Y %H:%M')}", subtitle_style))
    elements.append(Spacer(1, 20))
    
    # Banner de confirmación
    confirmation_style = ParagraphStyle(
        'Confirmation',
        parent=styles['Normal'],
        fontSize=11,
        textColor=colors.HexColor('#28a745'),
        spaceAfter=15,
        alignment=TA_CENTER,
        fontName='Helvetica-Bold'
    )
    elements.append(Paragraph(f"✓ {len(pendientes)} PACIENTE(S) AGREGADO(S) EXITOSAMENTE", confirmation_style))
    elements.append(Paragraph("Estado: PENDIENTE DE FACTURACIÓN", subtitle_style))
    elements.append(Spacer(1, 15))
    
    # Crear tabla
    data = [['No.', 'NSS', 'Nombre', 'Fecha', 'Servicio', 'Monto', 'ARS']]
    
    total = 0
    for idx, p in enumerate(pendientes, 1):
        data.append([
            str(idx),
            str(p['nss']),
            str(p['nombre_paciente'])[:25],  # Limitar nombre
            formato_fecha_pdf(p['fecha_servicio']),
            str(p['descripcion_servicio'])[:30],  # Limitar servicio
            f"{p['monto']:,.2f}",
            str(p['nombre_ars'])[:15]  # Limitar ARS
        ])
        total += p['monto']
    
    # Agregar fila de total
    data.append(['', '', '', '', 'TOTAL:', f"{total:,.2f}", ''])
    
    # Crear tabla con estilos - ajustar anchos de columna
    t = Table(data, colWidths=[0.5*inch, 1.1*inch, 1.9*inch, 0.9*inch, 2*inch, 1*inch, 1.1*inch])
    
    t.setStyle(TableStyle([
        # Encabezado - Color oscuro #B89BA3
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#B89BA3')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 10),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 10),
        ('TOPPADDING', (0, 0), (-1, 0), 10),
        
        # Datos
        ('BACKGROUND', (0, 1), (-1, -2), colors.white),
        ('TEXTCOLOR', (0, 1), (-1, -2), colors.HexColor('#282828')),
        ('ALIGN', (0, 1), (0, -1), 'CENTER'),  # No. centrado
        ('ALIGN', (5, 1), (5, -1), 'RIGHT'),    # Monto alineado a derecha
        ('FONTNAME', (0, 1), (-1, -1), 'Helvetica'),
        ('FONTSIZE', (0, 1), (-1, -1), 9),
        ('ROWBACKGROUNDS', (0, 1), (-1, -2), [colors.white, colors.HexColor('#F8F4F5')]),
        
        # Total - Color gris más oscuro
        ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#9A9A9B')),
        ('TEXTCOLOR', (0, -1), (-1, -1), colors.white),
        ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
        ('FONTSIZE', (0, -1), (-1, -1), 11),
        ('ALIGN', (4, -1), (5, -1), 'RIGHT'),
        
        # Bordes
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#B89BA3')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 1), (-1, -1), 7),
        ('BOTTOMPADDING', (0, 1), (-1, -1), 7),
    ]))
    
    elements.append(t)
    elements.append(Spacer(1, 20))
    
    # Información adicional
    info_style = ParagraphStyle(
        'Info',
        parent=styles['Normal'],
        fontSize=9,
        textColor=colors.HexColor('#666666'),
        alignment=TA_LEFT
    )
    elements.append(Paragraph(f"<b>Total de pacientes agregados:</b> {len(pendientes)}", info_style))
    elements.append(Paragraph(f"<b>Monto total:</b> {total:,.2f}", info_style))
    elements.append(Paragraph(f"<b>Médico:</b> {pendientes[0]['medico_nombre']}", info_style))
    elements.append(Paragraph(f"<b>ARS:</b> {pendientes[0]['nombre_ars']}", info_style))
    
    # Nota importante
    elements.append(Spacer(1, 20))
    note_style = ParagraphStyle(
        'Note',
        parent=styles['Normal'],
        fontSize=9,
        textColor=colors.HexColor('#dc3545'),
        alignment=TA_CENTER,
        fontName='Helvetica-Bold'
    )
    elements.append(Paragraph("IMPORTANTE: Estos pacientes están PENDIENTES DE FACTURACIÓN", note_style))
    
    # Pie de página
    elements.append(Spacer(1, 20))
    footer_style = ParagraphStyle(
        'Footer',
        parent=styles['Normal'],
        fontSize=8,
        textColor=colors.HexColor('#999999'),
        alignment=TA_CENTER
    )
    elements.append(Paragraph("Este documento es una constancia de los pacientes agregados al sistema.", footer_style))
    elements.append(Paragraph(f"{medico_nombre} - {medico_especialidad}", footer_style))
    
    # Construir PDF
    doc.build(elements)
    
    # Obtener PDF del buffer
    buffer.seek(0)
    
    # Enviar el PDF por email si el médico tiene email registrado
    if medico_email:
        # Crear una copia del buffer para el email
        email_buffer = BytesIO(buffer.getvalue())
        buffer.seek(0)  # Resetear el buffer original
        
        # Enviar email con PDF adjunto de manera asíncrona (no bloquea la descarga)
        threading.Thread(target=enviar_email_pdf_pacientes, args=(
            medico_email,
            medico_nombre,
            email_buffer,
            len(pendientes),
            total
        )).start()
        
        flash(f'✅ PDF enviado al correo: {medico_email}', 'success')
    else:
        flash('⚠️ El médico no tiene email registrado. Solo se descargará el PDF.', 'warning')
    
    # Enviar el PDF directamente para descargar
    return send_file(
        buffer,
        mimetype='application/pdf',
        as_attachment=True,
        download_name=f'constancia_pacientes_{datetime.now().strftime("%Y%m%d_%H%M%S")}.pdf'
    )

@app.route('/facturacion/pacientes-pendientes/agregar', methods=['GET', 'POST'])
@login_required
def facturacion_facturas_nueva():
    """Agregar pacientes pendientes de facturación"""
    if request.method == 'POST':
        conn = None
        try:
            conn = get_db_connection()
            fecha_hoy_rd = obtener_fecha_rd()
            from datetime import date
            fecha_minima_rd = fecha_minima_consulta_rd(fecha_hoy_rd)
            
            # Datos del encabezado
            medico_id = request.form.get('medico_id')
            ars_id = request.form.get('ars_id')
            
            # Datos de las líneas (vienen como JSON)
            import json
            lineas_json = request.form.get('lineas_json')
            lineas = json.loads(lineas_json) if lineas_json else []
            
            if not medico_id or not ars_id:
                flash('Médico y ARS son obligatorios', 'error')
                return redirect(url_for('facturacion_facturas_nueva'))
            
            if not lineas:
                flash('Debe agregar al menos un paciente', 'error')
                return redirect(url_for('facturacion_facturas_nueva'))
            
            cursor = conn.cursor()
            
            # Lista para guardar los IDs de los registros creados
            ids_creados = []
            errores = []
            errores_validacion = []
            resumen_lineas = []  # Para feedback detallado al usuario (se mostrará al volver al listado)
            
            # Procesar cada línea como PENDIENTE (sin factura_id)
            for idx, linea in enumerate(lineas, start=1):
                nss_raw = linea.get('nss', '')
                nombre_raw = linea.get('nombre', '')
                fecha_servicio = linea.get('fecha', '')
                autorizacion_raw = linea.get('autorizacion', '')
                servicio_raw = linea.get('servicio', '')
                monto_raw = linea.get('monto', 0)

                # Validaciones de caracteres (integridad)
                try:
                    nss = _validate_or_raise(nss_raw, _RE_NSS, 'NSS', idx=idx, max_len=20)
                    nombre = _validate_or_raise(nombre_raw, _RE_NOMBRE, 'Nombre del paciente', idx=idx, max_len=200)
                    servicio_desc = _validate_or_raise(servicio_raw, _RE_TEXTO_GENERAL, 'Servicio', idx=idx, max_len=200)
                    autorizacion = _validate_or_raise(autorizacion_raw, _RE_AUTORIZACION, 'Autorización', idx=idx, max_len=50, required=False)
                except ValueError as ve:
                    errores_validacion.append(str(ve))
                    resumen_lineas.append({
                        'linea': idx,
                        'nss': str(nss_raw or '').strip(),
                        'nombre': str(nombre_raw or '').strip(),
                        'fecha': str(fecha_servicio or '').strip(),
                        'autorizacion': str(autorizacion_raw or '').strip(),
                        'servicio': str(servicio_raw or '').strip(),
                        'monto': monto_raw,
                        'resultado': 'error',
                        'detalle': str(ve),
                    })
                    continue

                # Monto numérico
                try:
                    monto = float(monto_raw or 0)
                except Exception:
                    errores_validacion.append(f'Línea {idx}: Monto inválido')
                    resumen_lineas.append({
                        'linea': idx,
                        'nss': nss,
                        'nombre': nombre,
                        'fecha': str(fecha_servicio or '').strip(),
                        'autorizacion': autorizacion,
                        'servicio': servicio_desc,
                        'monto': monto_raw,
                        'resultado': 'error',
                        'detalle': 'Monto inválido',
                    })
                    continue

                # VALIDACIÓN: Fecha no puede ser futura (zona horaria RD)
                try:
                    from datetime import date
                    fecha_str = str(fecha_servicio or '').strip()
                except Exception:
                    fecha_str = ''
                try:
                    fecha_obj = date.fromisoformat(fecha_str[:10]) if fecha_str else None
                except Exception:
                    fecha_obj = None
                if not fecha_obj:
                    errores_validacion.append(f'Línea {idx}: Fecha de consulta inválida (use YYYY-MM-DD)')
                    resumen_lineas.append({
                        'linea': idx,
                        'nss': nss,
                        'nombre': nombre,
                        'fecha': str(fecha_servicio or '').strip(),
                        'autorizacion': autorizacion,
                        'servicio': servicio_desc,
                        'monto': monto,
                        'resultado': 'error',
                        'detalle': 'Fecha inválida (use YYYY-MM-DD)',
                    })
                    continue
                if fecha_obj > fecha_hoy_rd:
                    errores_validacion.append(f'Línea {idx}: La fecha de consulta no puede ser futura')
                    resumen_lineas.append({
                        'linea': idx,
                        'nss': nss,
                        'nombre': nombre,
                        'fecha': fecha_obj.strftime('%Y-%m-%d'),
                        'autorizacion': autorizacion,
                        'servicio': servicio_desc,
                        'monto': monto,
                        'resultado': 'error',
                        'detalle': 'Fecha futura no permitida',
                    })
                    continue
                if fecha_obj < fecha_minima_rd:
                    errores_validacion.append(f'Línea {idx}: La fecha de consulta no puede ser anterior a {FECHA_MIN_CONSULTA_DIAS} días (mínimo {fecha_minima_rd.strftime("%Y-%m-%d")})')
                    resumen_lineas.append({
                        'linea': idx,
                        'nss': nss,
                        'nombre': nombre,
                        'fecha': fecha_obj.strftime('%Y-%m-%d'),
                        'autorizacion': autorizacion,
                        'servicio': servicio_desc,
                        'monto': monto,
                        'resultado': 'error',
                        'detalle': f'Fecha fuera de rango (mínimo {fecha_minima_rd.strftime("%Y-%m-%d")})',
                    })
                    continue
                
                # VALIDACIÓN: Verificar si ya existe el mismo registro (NSS + FECHA + AUTORIZACIÓN + ARS)
                duplicado = conn.execute('''
                    SELECT * FROM facturas_detalle 
                    WHERE nss = %s AND fecha_servicio = %s AND autorizacion = %s AND ars_id = %s
                ''', (nss, fecha_servicio, autorizacion, ars_id)).fetchone()
                
                if duplicado:
                    errores.append(f'Línea {idx}: Registro duplicado - NSS {nss}, Fecha {fecha_servicio}, Autorización {autorizacion} ya existe')
                    resumen_lineas.append({
                        'linea': idx,
                        'nss': nss,
                        'nombre': nombre,
                        'fecha': str(fecha_servicio or '').strip(),
                        'autorizacion': autorizacion,
                        'servicio': servicio_desc,
                        'monto': monto,
                        'resultado': 'omitido',
                        'detalle': 'Registro duplicado (ya existe)',
                    })
                    continue
                
                # Buscar o crear paciente (llave única: NSS + ARS)
                paciente = conn.execute('SELECT * FROM pacientes WHERE nss = %s AND ars_id = %s', 
                                       (nss, ars_id)).fetchone()
                if paciente:
                    paciente_id = paciente['id']
                    # Actualizar nombre si cambió
                    conn.execute('UPDATE pacientes SET nombre = %s WHERE id = %s',
                               (nombre, paciente_id))
                else:
                    # Crear nuevo paciente con esta combinación NSS + ARS
                    cursor.execute('INSERT INTO pacientes (nss, nombre, ars_id) VALUES (%s, %s, %s)',
                                 (nss, nombre, ars_id))
                    paciente_id = cursor.lastrowid
                
                # Buscar o crear servicio
                servicio = conn.execute('SELECT * FROM tipos_servicios WHERE descripcion = %s AND activo = 1',
                                      (servicio_desc,)).fetchone()
                if servicio:
                    servicio_id = servicio['id']
                else:
                    # Crear servicio automáticamente
                    cursor.execute('INSERT INTO tipos_servicios (descripcion, precio_base) VALUES (%s, %s)',
                                 (servicio_desc, monto))
                    servicio_id = cursor.lastrowid
                
                # Insertar registro PENDIENTE (sin factura_id)
                # medico_id: Médico que FACTURA (NULL - se asignará al generar la factura)
                # medico_consulta: Médico que ATENDIÓ al paciente (el seleccionado en el formulario)
                cursor.execute('''
                    INSERT INTO facturas_detalle 
                    (paciente_id, nss, nombre_paciente, fecha_servicio, autorizacion, 
                     servicio_id, descripcion_servicio, monto, medico_id, medico_consulta, ars_id, estado)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NULL, %s, %s, 'pendiente')
                ''', (paciente_id, nss, nombre, fecha_servicio, autorizacion, 
                     servicio_id, servicio_desc, monto, medico_id, ars_id))
                
                # Guardar el ID del registro creado
                creado_id = cursor.lastrowid
                ids_creados.append(creado_id)
                resumen_lineas.append({
                    'linea': idx,
                    'id': creado_id,
                    'nss': nss,
                    'nombre': nombre,
                    'fecha': str(fecha_servicio or '').strip(),
                    'autorizacion': autorizacion,
                    'servicio': servicio_desc,
                    'monto': monto,
                    'resultado': 'creado',
                    'detalle': 'OK',
                })

            # Si hubo errores de validación, NO guardar nada (integridad)
            if errores_validacion:
                conn.rollback()
                # Guardar resumen para mostrar al volver (solo primeras 25 líneas para no inflar sesión)
                session['resumen_carga_pendientes'] = {
                    'total_enviado': len(lineas),
                    'total_creado': 0,
                    'ids_creados': [],
                    'lineas': resumen_lineas[:25],
                    'nota': 'No se guardó nada por errores de validación.',
                }
                flash('❌ No se guardó nada. Corrige los caracteres inválidos en los campos.', 'error')
                for err in errores_validacion[:8]:
                    flash(err, 'error')
                if len(errores_validacion) > 8:
                    flash(f'... y {len(errores_validacion) - 8} más.', 'warning')
                return redirect(url_for('facturacion_facturas_nueva'))
            
            # Si no se creó ningún registro, no confirmar cambios
            if not ids_creados:
                conn.rollback()
                session['resumen_carga_pendientes'] = {
                    'total_enviado': len(lineas),
                    'total_creado': 0,
                    'ids_creados': [],
                    'lineas': resumen_lineas[:25],
                    'nota': 'No se guardó nada.',
                }
                if errores:
                    # Mostrar un resumen + primeros errores (evita spam)
                    flash(f'❌ No se agregó ningún paciente. Se detectaron {len(errores)} registro(s) duplicado(s).', 'error')
                    for error in errores[:5]:
                        flash(error, 'error')
                    if len(errores) > 5:
                        flash(f'... y {len(errores) - 5} más. Revise su Excel/tabla antes de reintentar.', 'warning')
                else:
                    flash('❌ No se agregó ningún paciente. Verifique los datos e intente nuevamente.', 'error')
                return redirect(url_for('facturacion_facturas_nueva'))

            # Confirmar registros creados (aunque existan duplicados omitidos)
            conn.commit()
            
            # Guardar los IDs en la sesión para generar el PDF
            session['ultimos_pacientes_agregados'] = ids_creados
            # IDs para resaltar en el listado (solo 1 vez)
            session['highlight_pendientes_ids'] = ids_creados
            session['descargar_pdf_pacientes'] = True  # Flag para disparar descarga automática
            # Resumen para mostrar al volver al listado (y que no se “pierdan” pacientes sin explicación)
            session['resumen_carga_pendientes'] = {
                'total_enviado': len(lineas),
                'total_creado': len(ids_creados),
                'ids_creados': ids_creados[:25],
                'lineas': resumen_lineas[:25],
                'nota': 'Resumen de la última carga.',
            }
            
            total_enviado = len(lineas)
            total_creado = len(ids_creados)
            flash(f'✅ {total_creado} de {total_enviado} paciente(s) agregado(s) como PENDIENTES DE FACTURACIÓN', 'success')

            if errores:
                flash(f'⚠️ Se omitieron {len(errores)} registro(s) por duplicados. Puede revisar los detalles en los mensajes de error.', 'warning')
                for error in errores[:5]:
                    flash(error, 'warning')
                if len(errores) > 5:
                    flash(f'... y {len(errores) - 5} más.', 'warning')
            
            # Redirigir al estado de facturación filtrado para que el usuario vea lo guardado
            return redirect(url_for('facturacion_pacientes_pendientes',
                                    estado='pendiente',
                                    medico_id=medico_id,
                                    ars_id=ars_id))
            
        except Exception as e:
            if conn:
                conn.rollback()
            flash(f'Error al agregar pacientes: {str(e)}', 'error')
            return redirect(url_for('facturacion_facturas_nueva'))
        finally:
            if conn:
                conn.close()
    
    # GET: Mostrar formulario
    conn = get_db_connection()
    try:
        # Filtrar médicos según el perfil del usuario
        if current_user.perfil == 'Registro de Facturas':
            # Solo mostrar el médico con el mismo email del usuario
            medicos = conn.execute('SELECT * FROM medicos WHERE activo = 1 AND email = %s ORDER BY nombre', (current_user.email,)).fetchall()
        else:
            # Administrador: mostrar todos los médicos
            medicos = conn.execute('SELECT * FROM medicos WHERE activo = 1 ORDER BY nombre').fetchall()
        
        ars_list = conn.execute('SELECT * FROM ars WHERE activo = 1 ORDER BY nombre_ars').fetchall()
        servicios_list = conn.execute('SELECT * FROM tipos_servicios WHERE activo = 1 ORDER BY descripcion').fetchall()
        
        # Obtener centros médicos de todos los médicos
        centros_medicos = conn.execute('''
            SELECT mc.medico_id, mc.centro_id, mc.es_defecto, c.nombre as centro_nombre
            FROM medico_centro mc
            JOIN centros_medicos c ON mc.centro_id = c.id
            WHERE mc.activo = 1 AND c.activo = 1
            ORDER BY mc.medico_id, mc.es_defecto DESC, c.nombre
        ''').fetchall()
        
        # Verificar si hay que descargar el PDF automáticamente
        descargar_pdf = session.pop('descargar_pdf_pacientes', False)
        
        return render_template('facturacion/facturas_form.html', 
                             medicos=medicos, 
                             ars_list=ars_list, 
                             servicios_list=servicios_list,
                             centros_medicos=centros_medicos,
                             descargar_pdf=descargar_pdf,
                             fecha_hoy_rd=obtener_fecha_rd().strftime('%Y-%m-%d'),
                             fecha_min_rd=fecha_minima_consulta_rd().strftime('%Y-%m-%d'))
    finally:
        conn.close()

# ========== DESCARGAR PLANTILLA EXCEL ==========
@app.route('/facturacion/descargar-plantilla-excel')
@login_required
def descargar_plantilla_excel():
    """Generar y descargar plantilla Excel para carga masiva"""
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment, Border, Side, Protection
        from openpyxl.utils import get_column_letter
        from openpyxl.worksheet.datavalidation import DataValidation
        from io import BytesIO
        hoy_rd = obtener_fecha_rd()
        from datetime import date
        min_rd = fecha_minima_consulta_rd(hoy_rd)
        
        # Crear un nuevo workbook
        wb = Workbook()
        
        # Hoja 1: Plantilla de Pacientes
        ws_pacientes = wb.active
        ws_pacientes.title = "Pacientes"
        
        # Encabezados
        headers = ['NSS', 'NOMBRE', 'FECHA', 'AUTORIZACIÓN', 'SERVICIO', 'MONTO']
        ws_pacientes.append(headers)
        
        # Estilo para encabezados
        header_fill = PatternFill(start_color="CEB0B7", end_color="CEB0B7", fill_type="solid")
        header_font = Font(bold=True, color="FFFFFF", size=12)
        header_alignment = Alignment(horizontal="center", vertical="center")
        
        # Aplicar estilo y protección a los encabezados
        for col_num, header in enumerate(headers, 1):
            cell = ws_pacientes.cell(row=1, column=col_num)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = header_alignment
            cell.protection = Protection(locked=True)  # Proteger encabezado
        
        # Ajustar ancho de columnas
        column_widths = {'A': 15, 'B': 30, 'C': 12, 'D': 15, 'E': 30, 'F': 12}
        for col, width in column_widths.items():
            ws_pacientes.column_dimensions[col].width = width
        
        # Hoja 2: Lista de Servicios
        ws_servicios = wb.create_sheet("Servicios Disponibles")
        ws_servicios.append(['SERVICIOS DISPONIBLES', 'PRECIO BASE'])
        
        # Encabezados hoja servicios
        for col_num in range(1, 3):
            cell = ws_servicios.cell(row=1, column=col_num)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = header_alignment
        
        # Obtener servicios de la base de datos
        conn = get_db_connection()
        servicios = conn.execute('SELECT descripcion, precio_base FROM tipos_servicios WHERE activo = 1 ORDER BY descripcion').fetchall()
        conn.close()
        
        # Validar que servicios no sea None
        if servicios is None:
            servicios = []
        
        for servicio in servicios:
            ws_servicios.append([servicio['descripcion'], f"{servicio['precio_base']:,.2f}" if servicio['precio_base'] else ''])
        
        # Ajustar ancho de columnas en hoja servicios
        ws_servicios.column_dimensions['A'].width = 40
        ws_servicios.column_dimensions['B'].width = 15
        
        # Crear lista desplegable para la columna SERVICIO (columna E)
        # Referencia: desde la fila 2 hasta la última fila con servicios en la hoja "Servicios Disponibles"
        num_servicios = len(servicios) if servicios else 0
        if num_servicios > 0:
            # Crear la validación de datos
            dv = DataValidation(
                type="list",
                formula1=f"'Servicios Disponibles'!$A$2:$A${num_servicios + 1}",
                allow_blank=False
            )
            dv.error = 'Seleccione un servicio de la lista'
            dv.errorTitle = 'Servicio Inválido'
            dv.prompt = 'Por favor seleccione un servicio de la lista desplegable'
            dv.promptTitle = 'Seleccionar Servicio'
            
            # Aplicar la validación a la columna E (SERVICIO) desde la fila 2 hasta la 1000
            ws_pacientes.add_data_validation(dv)
            dv.add('E2:E1000')

        # Validación de FECHA (columna C): no permitir fechas futuras.
        dv_fecha = DataValidation(
            type="date",
            operator="between",
            formula1=f"DATE({min_rd.year},{min_rd.month},{min_rd.day})",
            formula2=f"DATE({hoy_rd.year},{hoy_rd.month},{hoy_rd.day})",
            allow_blank=False
        )
        dv_fecha.error = f'La FECHA debe ser válida. No puede ser futura ni anterior a {FECHA_MIN_CONSULTA_DIAS} días.'
        dv_fecha.errorTitle = 'Fecha inválida'
        dv_fecha.prompt = f'Seleccione una fecha (DD/MM/AAAA). Rango permitido: últimos {FECHA_MIN_CONSULTA_DIAS} días hasta hoy.'
        dv_fecha.promptTitle = 'Fecha de consulta'
        ws_pacientes.add_data_validation(dv_fecha)
        dv_fecha.add('C2:C1000')
        
        # Agregar filas vacías para poder aplicar protección
        # Agregamos al menos 100 filas vacías para que el usuario pueda trabajar
        for i in range(2, 102):  # Filas 2 a 101
            ws_pacientes.append(['', '', '', '', '', ''])
        
        # Desbloquear las celdas de datos (filas 2 en adelante) y alinear a la izquierda
        alineacion_izquierda = Alignment(horizontal='left', vertical='center')
        for row in range(2, 102):
            for col in range(1, 7):  # Columnas A-F (1-6)
                cell = ws_pacientes.cell(row=row, column=col)
                cell.protection = Protection(locked=False)
                cell.alignment = alineacion_izquierda
                if col == 3:  # FECHA
                    cell.number_format = 'DD/MM/YYYY'
        
        # Proteger la hoja de Pacientes (solo el encabezado quedará bloqueado)
        ws_pacientes.protection.sheet = True
        ws_pacientes.protection.password = ''  # Sin contraseña para facilitar uso
        ws_pacientes.protection.enable()
        
        # Hoja 3: Instrucciones
        ws_instrucciones = wb.create_sheet("Instrucciones")
        instrucciones = [
            ['INSTRUCCIONES PARA CARGAR PACIENTES'],
            [''],
            ['1. Complete la hoja "Pacientes" con los datos de los pacientes'],
            ['2. NSS: Solo números y guiones (ej: 001-234-5678)'],
            ['3. NOMBRE: Nombre completo del paciente'],
            [f'4. FECHA: Formato DD/MM/AAAA (ej: 16/10/2025). Rango permitido: últimos {FECHA_MIN_CONSULTA_DIAS} días hasta hoy.'],
            ['5. AUTORIZACIÓN: Solo números, debe ser única para cada paciente'],
            ['6. SERVICIO: Seleccione de la lista desplegable (se alimenta de la hoja "Servicios Disponibles")'],
            ['7. MONTO: Cantidad en pesos (solo números)'],
            [''],
            ['IMPORTANTE:'],
            ['- Los encabezados están protegidos y NO se pueden modificar'],
            ['- La columna SERVICIO tiene lista desplegable - haga clic en la flecha para seleccionar'],
            ['- Cada autorización debe ser única'],
            ['- Complete directamente desde la fila 2'],
            [''],
            ['NOTA: Antes de cargar, debe seleccionar el Médico y ARS en la página web']
        ]
        
        for row in instrucciones:
            ws_instrucciones.append(row)
        
        # Estilo para título de instrucciones
        ws_instrucciones.cell(row=1, column=1).font = Font(bold=True, size=14, color="CEB0B7")
        ws_instrucciones.cell(row=11, column=1).font = Font(bold=True, size=12, color="B89BA3")
        
        ws_instrucciones.column_dimensions['A'].width = 70
        
        # Guardar en memoria
        buffer = BytesIO()
        wb.save(buffer)
        buffer.seek(0)
        
        return send_file(
            buffer,
            as_attachment=True,
            download_name=f'plantilla_pacientes_{datetime.now().strftime("%Y%m%d")}.xlsx',
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        
    except Exception as e:
        import traceback
        error_detallado = traceback.format_exc()
        print(f"❌ ERROR AL GENERAR PLANTILLA EXCEL:\n{error_detallado}")
        flash(f'Error al generar plantilla: {str(e)}', 'error')
        return redirect(url_for('facturacion_facturas_nueva'))

# ========== PROCESAR CARGA DESDE EXCEL ==========
@app.route('/facturacion/procesar-excel', methods=['POST'])
@login_required
def procesar_excel():
    """Procesar archivo Excel cargado y retornar JSON con los datos"""
    try:
        from openpyxl import load_workbook
        from datetime import datetime, date
        
        # Verificar que se subió un archivo
        if 'archivo_excel' not in request.files:
            return jsonify({'error': 'No se subió ningún archivo'}), 400
        
        file = request.files['archivo_excel']
        
        if file.filename == '':
            return jsonify({'error': 'No se seleccionó ningún archivo'}), 400
        
        if not file.filename.endswith(('.xlsx', '.xls')):
            return jsonify({'error': 'El archivo debe ser formato Excel (.xlsx o .xls)'}), 400
        
        # Leer el archivo Excel
        wb = load_workbook(file, data_only=True)
        ws = wb['Pacientes']
        hoy_rd = obtener_fecha_rd()
        from datetime import date
        min_rd = fecha_minima_consulta_rd(hoy_rd)
        
        pacientes = []
        errores = []
        autorizaciones_usadas = set()
        total_filas_con_datos = 0
        
        # Leer filas (saltar encabezado)
        for row_num, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
            # Saltar filas vacías
            if not any(row):
                continue

            total_filas_con_datos += 1
            
            nss_raw, nombre_raw, fecha_raw, autorizacion_raw, servicio_raw, monto_raw = row[0], row[1], row[2], row[3], row[4], row[5]
            
            # ========== VALIDACIÓN 1: Campos Obligatorios ==========
            if not nss_raw or not nombre_raw:
                errores.append(f'❌ Fila {row_num}: NSS y NOMBRE son obligatorios')
                continue
            
            # ========== VALIDACIÓN 2: NSS (Solo números y guiones) ==========
            import re
            # Limpiar NSS: si Excel lo convirtió a float (ej: 136605324.0), remover decimales
            try:
                # Si es un número, convertir a int para eliminar decimales espurios
                nss_temp = float(nss_raw)
                if nss_temp.is_integer():
                    nss = str(int(nss_temp)).strip()
                else:
                    nss = str(nss_raw).strip()
            except (ValueError, TypeError):
                # Si no es número, usar como string (puede tener guiones)
                nss = str(nss_raw).strip()
            
            if not re.match(r'^[0-9\-]+$', nss):
                errores.append(f'❌ Fila {row_num}: NSS "{nss}" solo debe contener números y guiones')
                continue
            
            # ========== VALIDACIÓN 3: NOMBRE (Sin números) ==========
            nombre = str(nombre_raw).strip().upper()
            if not nombre:
                errores.append(f'❌ Fila {row_num}: NOMBRE no puede estar vacío')
                continue
            
            # ========== VALIDACIÓN 4: FECHA (Formato válido) ==========
            if not fecha_raw:
                errores.append(f'❌ Fila {row_num}: FECHA es obligatoria (formato DD/MM/AAAA)')
                continue

            fecha = ''
            fecha_obj_date = None
            try:
                # Si Excel la trae como date/datetime
                if hasattr(fecha_raw, 'strftime'):
                    fecha = fecha_raw.strftime('%Y-%m-%d')
                    try:
                        fecha_obj_date = date.fromisoformat(fecha)
                    except Exception:
                        fecha_obj_date = None
                else:
                    fecha_str = str(fecha_raw).strip()
                    # Requerido: DD/MM/AAAA
                    import re
                    if not re.match(r'^\d{2}/\d{2}/\d{4}$', fecha_str):
                        errores.append(f'❌ Fila {row_num}: FECHA "{fecha_str}" debe ser DD/MM/AAAA')
                        continue
                    fecha_dt = datetime.strptime(fecha_str, '%d/%m/%Y')
                    fecha_obj_date = fecha_dt.date()
                    fecha = fecha_dt.strftime('%Y-%m-%d')
            except Exception:
                errores.append(f'❌ Fila {row_num}: FECHA inválida. Use DD/MM/AAAA (ej: 05/02/2026)')
                continue

            if not fecha_obj_date:
                errores.append(f'❌ Fila {row_num}: FECHA inválida. Use DD/MM/AAAA')
                continue

            if fecha_obj_date > hoy_rd:
                errores.append(f'❌ Fila {row_num}: FECHA {fecha_obj_date.strftime("%d/%m/%Y")} no puede ser futura (máximo hoy)')
                continue
            if fecha_obj_date < min_rd:
                errores.append(f'❌ Fila {row_num}: FECHA {fecha_obj_date.strftime("%d/%m/%Y")} no puede ser anterior a {FECHA_MIN_CONSULTA_DIAS} días (mínimo {min_rd.strftime("%d/%m/%Y")})')
                continue
            
            # ========== VALIDACIÓN 5: AUTORIZACIÓN (Alfanumérico y única) ==========
            autorizacion = ''
            if autorizacion_raw:
                # Convertir a string y limpiar (eliminar espacios en blanco)
                autorizacion = str(autorizacion_raw).strip().upper()
                
                # Si viene como número decimal (ej: 123.0), convertir a entero primero
                try:
                    if '.' in autorizacion and autorizacion.replace('.', '').replace('-', '').isdigit():
                        autorizacion = str(int(float(autorizacion_raw)))
                except:
                    pass
                
                # Validar que no esté vacío después de limpiar
                if not autorizacion:
                    errores.append(f'❌ Fila {row_num}: AUTORIZACIÓN no puede estar vacía')
                    continue
                
                # Validar longitud máxima
                if len(autorizacion) > 50:
                    errores.append(f'❌ Fila {row_num}: AUTORIZACIÓN "{autorizacion}" supera los 50 caracteres')
                    continue
                
                # Validar que sea única
                if autorizacion in autorizaciones_usadas:
                    errores.append(f'❌ Fila {row_num}: AUTORIZACIÓN "{autorizacion}" está duplicada en el Excel')
                    continue
                
                autorizaciones_usadas.add(autorizacion)
            
            # ========== VALIDACIÓN 6: SERVICIO (Sin números) ==========
            servicio = str(servicio_raw).strip().upper() if servicio_raw else 'CONSULTA'
            
            # Verificar que no contenga números
            if any(char.isdigit() for char in servicio):
                errores.append(f'❌ Fila {row_num}: SERVICIO "{servicio}" no debe contener números')
                continue
            
            if not servicio:
                servicio = 'CONSULTA'
            
            # ========== VALIDACIÓN 7: MONTO (Debe ser numérico positivo) ==========
            monto = 0
            if monto_raw:
                try:
                    monto = float(monto_raw)
                    if monto < 0:
                        errores.append(f'⚠️ Fila {row_num}: MONTO no puede ser negativo, usando 0')
                        monto = 0
                except:
                    errores.append(f'❌ Fila {row_num}: MONTO "{monto_raw}" no es un número válido')
                    continue
            
            # Si llegó hasta aquí, la fila es válida
            pacientes.append({
                'nss': nss,
                'nombre': nombre,
                'fecha': fecha,
                'autorizacion': autorizacion,
                'servicio': servicio,
                'monto': monto,
                'fila': row_num
            })

        total_omitidos = max(total_filas_con_datos - len(pacientes), 0)
        payload_base = {
            'total_excel': total_filas_con_datos,
            'total_validos': len(pacientes),
            'total_omitidos': total_omitidos,
            'errores': errores,
            'total_errores': len(errores),
        }

        if not pacientes:
            msg = (
                'El archivo tiene errores. Corrija FECHA (DD/MM/AAAA) y vuelva a cargar.'
                if errores else
                'El archivo no contiene datos válidos'
            )
            return jsonify({'error': msg, **payload_base}), 400

        return jsonify({
            'success': True,
            'partial': bool(errores),
            'pacientes': pacientes,
            'total': len(pacientes),
            **payload_base
        })
        
    except Exception as e:
        return jsonify({'error': f'Error al procesar Excel: {str(e)}'}), 500

# ========== GENERAR FACTURAS ==========
# PÁGINA DESACTIVADA - Se usa /facturacion/historico en su lugar
# @app.route('/facturacion/facturas')
# @login_required
# def facturacion_facturas():
#     """Lista de Facturas Generadas"""
#     conn = get_db_connection()
#     facturas = conn.execute('''
#         SELECT f.*, m.nombre as medico_nombre, a.nombre_ars,
#                (SELECT COUNT(*) FROM facturas_detalle WHERE factura_id = f.id) as num_pacientes
#         FROM facturas f
#         JOIN medicos m ON f.medico_id = m.id
#         JOIN ars a ON f.ars_id = a.id
#         WHERE f.activo = 1
#         ORDER BY f.created_at DESC
#     ''').fetchall()
#     conn.close()
#     return render_template('facturacion/facturas.html', facturas=facturas)

@app.route('/facturacion/generar-factura', methods=['GET', 'POST'])
@login_required
def facturacion_generar():
    """Generar factura desde pacientes pendientes - PASO A PASO"""
    conn = get_db_connection()
    
    if request.method == 'POST':
        # Verificar si es el paso de configuración o el paso final
        step = request.form.get('step', '1')
        
        if step == '1':
            # PASO 1: Configurar parámetros iniciales
            ars_id = request.form.get('ars_id', type=int)
            ncf_id = request.form.get('ncf_id', type=int)
            medico_factura_id = request.form.get('medico_factura_id', type=int)
            fecha_factura = request.form.get('fecha_factura')
            
            if not ars_id or not ncf_id or not medico_factura_id or not fecha_factura:
                flash('Todos los campos son obligatorios', 'error')
                return redirect(url_for('facturacion_generar'))
            
            # Verificar que el médico esté habilitado para facturar
            medico_habilitado = conn.execute('SELECT * FROM medicos WHERE id = %s AND activo = 1 AND factura = 1', 
                                             (medico_factura_id,)).fetchone()
            if not medico_habilitado:
                flash('El médico seleccionado no está habilitado para facturar', 'error')
                return redirect(url_for('facturacion_generar'))
            
            # Obtener TODOS los pacientes pendientes de esta ARS
            # Usar LEFT JOIN para medicos en caso de que medico_consulta sea NULL o inválido
            pendientes = conn.execute('''
                SELECT fd.*, 
                       COALESCE(m.nombre, 'Sin médico asignado') as medico_nombre, 
                       a.nombre_ars, 
                       COALESCE(p.nombre, fd.nombre_paciente) as paciente_nombre_completo
                FROM facturas_detalle fd
                LEFT JOIN medicos m ON fd.medico_consulta = m.id
                JOIN ars a ON fd.ars_id = a.id
                LEFT JOIN pacientes p ON fd.paciente_id = p.id
                WHERE fd.estado = 'pendiente' AND fd.ars_id = %s
                ORDER BY fd.fecha_servicio DESC
            ''', (ars_id,)).fetchall()
            
            # DEBUG: Registrar cuántos pacientes se encontraron
            print(f"\n{'='*60}")
            print(f"DEBUG - PACIENTES PENDIENTES ENCONTRADOS")
            print(f"{'='*60}")
            print(f"ARS ID: {ars_id}")
            print(f"Total pacientes: {len(pendientes)}")
            print(f"IDs de pacientes: {[p['id'] for p in pendientes]}")
            if pendientes:
                print(f"Nombres: {[p['nombre_paciente'] for p in pendientes]}")
            print(f"{'='*60}\n")
            
            # Obtener info de ARS, NCF y Médico para facturar
            ars = conn.execute('SELECT * FROM ars WHERE id = %s', (ars_id,)).fetchone()
            ncf = conn.execute('SELECT * FROM ncf WHERE id = %s', (ncf_id,)).fetchone()
            
            # Obtener lista de médicos únicos en los pendientes (para filtro visual)
            # Usar LEFT JOIN para incluir registros sin médico asignado
            medicos = conn.execute('''
                SELECT DISTINCT m.id, m.nombre 
                FROM facturas_detalle fd
                LEFT JOIN medicos m ON fd.medico_consulta = m.id
                WHERE fd.estado = 'pendiente' AND fd.ars_id = %s AND m.id IS NOT NULL
                ORDER BY m.nombre
            ''', (ars_id,)).fetchall()
            
            conn.close()
            
            return render_template('facturacion/generar_factura_step2.html',
                                 pendientes=pendientes,
                                 ars=ars,
                                 ncf=ncf,
                                 fecha_factura=fecha_factura,
                                 medicos=medicos,
                                 medico_factura_id=medico_factura_id,
                                 medico_factura_nombre=medico_habilitado['nombre'])
        
        # PASO 2: Mostrar vista previa de la factura
        if step == '2':
            import json
            pacientes_ids = request.form.get('pacientes_ids')
            ids_list = json.loads(pacientes_ids) if pacientes_ids else []
            
            # Obtener parámetros del formulario
            ars_id = request.form.get('ars_id', type=int)
            ncf_id = request.form.get('ncf_id', type=int)
            medico_factura_id = request.form.get('medico_factura_id', type=int)
            fecha_factura = request.form.get('fecha_factura')
            
            if not ids_list:
                flash('Debe seleccionar al menos un paciente', 'error')
                return redirect(url_for('facturacion_generar'))
            
            if not ars_id or not ncf_id or not medico_factura_id or not fecha_factura:
                flash('Faltan parámetros de configuración', 'error')
                return redirect(url_for('facturacion_generar'))
            
            # Obtener datos de los pacientes seleccionados (SIN datos del médico)
            placeholders = ','.join(['%s' for _ in ids_list])
            pacientes = conn.execute(f'''
                SELECT fd.*
                FROM facturas_detalle fd
                WHERE fd.id IN ({placeholders}) AND fd.estado = 'pendiente' AND fd.ars_id = %s
            ''', ids_list + [ars_id]).fetchall()
            
            if not pacientes:
                flash('No se encontraron pacientes pendientes válidos', 'error')
                return redirect(url_for('facturacion_generar'))

            # VALIDACIÓN: La fecha de la factura debe ser >= fecha de consulta más reciente
            try:
                from datetime import date, datetime

                fecha_factura_date = date.fromisoformat(str(fecha_factura)[:10])
                fechas_pacientes = []
                for p in pacientes:
                    fs = p.get('fecha_servicio')
                    if not fs:
                        continue
                    if hasattr(fs, 'date'):
                        # datetime -> date, date -> date
                        fs_date = fs.date() if hasattr(fs, 'hour') else fs
                        fechas_pacientes.append(fs_date)
                    elif isinstance(fs, str):
                        fs_str = fs.strip()
                        # intentar varios formatos comunes
                        for fmt in ['%Y-%m-%d', '%Y-%m-%d %H:%M:%S', '%d/%m/%Y']:
                            try:
                                fechas_pacientes.append(datetime.strptime(fs_str, fmt).date())
                                break
                            except Exception:
                                continue

                if fechas_pacientes:
                    max_fecha_paciente = max(fechas_pacientes)
                    if fecha_factura_date < max_fecha_paciente:
                        flash(
                            f'❌ La fecha de la factura ({fecha_factura_date.strftime("%d/%m/%Y")}) debe ser mayor o igual a '
                            f'la fecha de consulta más reciente ({max_fecha_paciente.strftime("%d/%m/%Y")}).',
                            'error'
                        )

                        # Re-render PASO 2 manteniendo selección
                        ars = conn.execute('SELECT * FROM ars WHERE id = %s', (ars_id,)).fetchone()
                        ncf = conn.execute('SELECT * FROM ncf WHERE id = %s', (ncf_id,)).fetchone()
                        medico = conn.execute('SELECT * FROM medicos WHERE id = %s AND activo = 1 AND factura = 1', (medico_factura_id,)).fetchone()

                        pendientes = conn.execute('''
                            SELECT fd.*, 
                                   COALESCE(m.nombre, 'Sin médico asignado') as medico_nombre, 
                                   a.nombre_ars, 
                                   COALESCE(p.nombre, fd.nombre_paciente) as paciente_nombre_completo
                            FROM facturas_detalle fd
                            LEFT JOIN medicos m ON fd.medico_consulta = m.id
                            JOIN ars a ON fd.ars_id = a.id
                            LEFT JOIN pacientes p ON fd.paciente_id = p.id
                            WHERE fd.estado = 'pendiente' AND fd.ars_id = %s
                            ORDER BY fd.fecha_servicio DESC
                        ''', (ars_id,)).fetchall()

                        medicos = conn.execute('''
                            SELECT DISTINCT m.id, m.nombre 
                            FROM facturas_detalle fd
                            LEFT JOIN medicos m ON fd.medico_consulta = m.id
                            WHERE fd.estado = 'pendiente' AND fd.ars_id = %s AND m.id IS NOT NULL
                            ORDER BY m.nombre
                        ''', (ars_id,)).fetchall()

                        conn.close()

                        return render_template(
                            'facturacion/generar_factura_step2.html',
                            pendientes=pendientes,
                            ars=ars,
                            ncf=ncf,
                            fecha_factura=fecha_factura,
                            medicos=medicos,
                            medico_factura_id=medico_factura_id,
                            medico_factura_nombre=(medico['nombre'] if medico else ''),
                            selected_ids=ids_list
                        )
            except Exception:
                # Si falla el parseo, no bloquear (se valida más adelante)
                pass
            
            # Obtener info del MÉDICO QUE FACTURA
            medico = conn.execute('''
                SELECT * FROM medicos WHERE id = %s AND activo = 1 AND factura = 1
            ''', (medico_factura_id,)).fetchone()
            
            if not medico:
                flash('El médico seleccionado no está habilitado para facturar', 'error')
                return redirect(url_for('facturacion_generar'))
            
            # Obtener info de ARS y NCF
            ars = conn.execute('SELECT * FROM ars WHERE id = %s', (ars_id,)).fetchone()
            ncf = conn.execute('SELECT * FROM ncf WHERE id = %s', (ncf_id,)).fetchone()
            
            # Calcular el próximo NCF
            proximo_numero = ncf['ultimo_numero'] + 1
            ncf_completo = f"{ncf['prefijo']}{str(proximo_numero).zfill(ncf['tamaño'])}"
            
            # Calcular total
            total = sum(p['monto'] for p in pacientes)
            
            # ITBIS = 0 (sin impuesto)
            itbis = 0
            total_final = total
            
            # Obtener centro médico por defecto del médico
            centro_medico = conn.execute('''
                SELECT c.nombre, c.direccion
                FROM medico_centro mc
                JOIN centros_medicos c ON mc.centro_id = c.id
                WHERE mc.medico_id = %s AND mc.es_defecto = 1 AND mc.activo = 1 AND c.activo = 1
                LIMIT 1
            ''', (medico_factura_id,)).fetchone()
            
            # Si no hay centro por defecto, buscar el primero disponible
            if not centro_medico:
                centro_medico = conn.execute('''
                    SELECT c.nombre, c.direccion
                    FROM medico_centro mc
                    JOIN centros_medicos c ON mc.centro_id = c.id
                    WHERE mc.medico_id = %s AND mc.activo = 1 AND c.activo = 1
                    LIMIT 1
                ''', (medico_factura_id,)).fetchone()
            
            # Si aún no hay centro, usar valores por defecto
            if not centro_medico:
                centro_medico = {
                    'nombre': 'Centro Oriental de Ginecología y Obstetricia',
                    'direccion': 'Zona Oriental, República Dominicana'
                }
            
            conn.close()
            
            # Mostrar vista previa con los datos del médico que factura
            return render_template('facturacion/vista_previa_factura.html',
                                 pacientes=pacientes,
                                 medico=medico,
                                 ars=ars,
                                 ncf=ncf,
                                 ncf_completo=ncf_completo,
                                 fecha_factura=fecha_factura,
                                 subtotal=total,
                                 itbis=itbis,
                                 total=total_final,
                                 pacientes_ids=json.dumps(ids_list),
                                 ars_id=ars_id,
                                 ncf_id=ncf_id,
                                 medico_factura_id=medico_factura_id,
                                 centro_medico=centro_medico)
    
    # GET: PASO 1 - Mostrar formulario para seleccionar ARS, NCF, Médico y fecha
    from datetime import date
    
    # Detectar si viene de dashboard (auto-fill)
    ars_id_prefill = request.args.get('ars_id', type=int)
    auto_mode = request.args.get('auto') == '1'
    
    # Variables para pre-llenar
    medico_id_prefill = None
    ncf_id_prefill = None
    mensaje_auto = None
    
    # Si viene de dashboard, pre-llenar datos
    if auto_mode and ars_id_prefill:
        # 1. Buscar médico asociado al usuario logueado
        medico_usuario = conn.execute(
            'SELECT id FROM medicos WHERE email = %s AND activo = 1 AND factura = 1',
            (current_user.email,)
        ).fetchone()
        
        if medico_usuario:
            medico_id_prefill = medico_usuario['id']
        else:
            # Si no hay médico asociado, usar el primero disponible (Opción B)
            primer_medico = conn.execute(
                'SELECT id FROM medicos WHERE activo = 1 AND factura = 1 ORDER BY nombre LIMIT 1'
            ).fetchone()
            if primer_medico:
                medico_id_prefill = primer_medico['id']
        
        # 2. Detectar tipo de NCF según ARS
        ars_info = conn.execute(
            'SELECT nombre_ars, ncf_id_default FROM ars WHERE id = %s',
            (ars_id_prefill,)
        ).fetchone()
        
        if ars_info:
            # Prioridad: usar NCF por defecto configurado en la ARS
            if ars_info.get('ncf_id_default'):
                ncf_id_prefill = ars_info['ncf_id_default']
            else:
                # Si es SENASA → Crédito Gubernamental
                if 'SENASA' in ars_info['nombre_ars'].upper():
                    ncf_gubernamental = conn.execute(
                        "SELECT id FROM ncf WHERE tipo LIKE '%Gubernamental%' AND activo = 1 ORDER BY id LIMIT 1"
                    ).fetchone()
                    if ncf_gubernamental:
                        ncf_id_prefill = ncf_gubernamental['id']
                else:
                    # Otras ARS → Crédito Fiscal
                    ncf_fiscal = conn.execute(
                        "SELECT id FROM ncf WHERE tipo LIKE '%Fiscal%' AND activo = 1 ORDER BY id LIMIT 1"
                    ).fetchone()
                    if ncf_fiscal:
                        ncf_id_prefill = ncf_fiscal['id']
            
            mensaje_auto = f"✅ Formulario pre-llenado para facturar: {ars_info['nombre_ars']}"
    
    # Obtener todas las ARS activas
    ars_list = conn.execute('''
        SELECT * FROM ars WHERE activo = 1 ORDER BY nombre_ars
    ''').fetchall()
    
    # Obtener todos los NCF activos
    ncf_list = conn.execute('''
        SELECT * FROM ncf WHERE activo = 1 ORDER BY tipo, prefijo
    ''').fetchall()
    
    # Obtener médicos habilitados para facturar
    medicos_habilitados = conn.execute('''
        SELECT * FROM medicos WHERE activo = 1 AND factura = 1 ORDER BY nombre
    ''').fetchall()
    
    conn.close()
    
    # Fecha actual por defecto (ajustada a zona horaria RD)
    fecha_hoy_rd = obtener_fecha_rd()
    fecha_actual_sql = fecha_hoy_rd.strftime('%Y-%m-%d')  # Para backend
    fecha_actual_visual = fecha_hoy_rd.strftime('%d/%m/%Y')  # Para mostrar dd/mm/yyyy
    
    return render_template('facturacion/generar_factura.html', 
                         ars_list=ars_list, 
                         ncf_list=ncf_list,
                         medicos_habilitados=medicos_habilitados,
                         fecha_actual=fecha_actual_sql,
                         fecha_actual_visual=fecha_actual_visual,
                         ars_id_prefill=ars_id_prefill,
                         medico_id_prefill=medico_id_prefill,
                         ncf_id_prefill=ncf_id_prefill,
                         auto_mode=auto_mode,
                         mensaje_auto=mensaje_auto)

@app.route('/facturacion/generar-factura-final', methods=['POST'])
@login_required
def facturacion_generar_final():
    """PASO 3: Generar factura definitiva, guardar, descargar y enviar"""
    print("🚀 INICIANDO GENERACIÓN DE FACTURA FINAL")
    conn = get_db_connection()
    
    try:
        import json
        from io import BytesIO
        
        pacientes_ids = request.form.get('pacientes_ids')
        print(f"📋 pacientes_ids recibido: {pacientes_ids}")
        ids_list = json.loads(pacientes_ids) if pacientes_ids else []
        print(f"📋 ids_list parseado: {ids_list}")
        
        # Obtener parámetros del formulario
        ars_id = request.form.get('ars_id', type=int)
        ncf_id = request.form.get('ncf_id', type=int)
        medico_factura_id = request.form.get('medico_factura_id', type=int)
        fecha_factura = request.form.get('fecha_factura')
        
        if not ids_list or not ars_id or not ncf_id or not medico_factura_id or not fecha_factura:
            error_msg = f'Faltan parámetros: ids_list={bool(ids_list)}, ars_id={ars_id}, ncf_id={ncf_id}, medico={medico_factura_id}, fecha={fecha_factura}'
            flash(error_msg, 'error')
            print(f"❌ ERROR: {error_msg}")  # Para debug
            return redirect(url_for('facturacion_generar'))
        
        # Obtener datos del MÉDICO QUE FACTURA
        medico = conn.execute('''
            SELECT * FROM medicos WHERE id = %s AND activo = 1 AND factura = 1
        ''', (medico_factura_id,)).fetchone()
        
        if not medico:
            flash('El médico seleccionado no está habilitado para facturar', 'error')
            return redirect(url_for('facturacion_generar'))
        
        medico_id = medico['id']
        medico_email = medico['email']
        
        # Obtener datos de los pacientes seleccionados
        placeholders = ','.join(['%s' for _ in ids_list])
        pacientes = conn.execute(f'''
            SELECT fd.*
            FROM facturas_detalle fd
            WHERE fd.id IN ({placeholders}) AND fd.estado = 'pendiente' AND fd.ars_id = %s
        ''', ids_list + [ars_id]).fetchall()
        
        if not pacientes:
            flash('No se encontraron pacientes pendientes válidos', 'error')
            return redirect(url_for('facturacion_generar'))

        # VALIDACIÓN (seguridad): Fecha factura >= fecha paciente más reciente
        try:
            from datetime import date, datetime
            fecha_factura_date = date.fromisoformat(str(fecha_factura)[:10])
            fechas_pacientes = []
            for p in pacientes:
                fs = p.get('fecha_servicio')
                if not fs:
                    continue
                if hasattr(fs, 'date'):
                    fs_date = fs.date() if hasattr(fs, 'hour') else fs
                    fechas_pacientes.append(fs_date)
                elif isinstance(fs, str):
                    fs_str = fs.strip()
                    for fmt in ['%Y-%m-%d', '%Y-%m-%d %H:%M:%S', '%d/%m/%Y']:
                        try:
                            fechas_pacientes.append(datetime.strptime(fs_str, fmt).date())
                            break
                        except Exception:
                            continue
            if fechas_pacientes:
                max_fecha_paciente = max(fechas_pacientes)
                if fecha_factura_date < max_fecha_paciente:
                    flash(
                        f'❌ No se puede generar la factura. La fecha de la factura ({fecha_factura_date.strftime("%d/%m/%Y")}) '
                        f'debe ser mayor o igual a la fecha de consulta más reciente ({max_fecha_paciente.strftime("%d/%m/%Y")}).',
                        'error'
                    )
                    return redirect(url_for('facturacion_generar', ars_id=ars_id))
        except Exception:
            pass
        
        # Calcular total
        total = sum(p['monto'] for p in pacientes)
        
        # Obtener y actualizar NCF (nunca reutilizar números ya usados localmente o enviados a DGII)
        ncf = conn.execute('SELECT * FROM ncf WHERE id = %s', (ncf_id,)).fetchone()
        ncf_row_alloc = dict(ncf) if not isinstance(ncf, dict) else ncf
        proximo_numero, ncf_completo, _encf_previsto = _next_unused_ncf(conn, ncf_row_alloc)
        
        # Crear factura
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO facturas (fecha_factura, medico_id, ars_id, ncf_id, ncf_numero, total)
            VALUES (%s, %s, %s, %s, %s, %s)
        ''', (fecha_factura, medico_id, ars_id, ncf_id, ncf_completo, total))
        
        factura_id = cursor.lastrowid
        
        # Actualizar el último número del NCF
        cursor.execute('''
            UPDATE ncf SET ultimo_numero = %s WHERE id = %s
        ''', (proximo_numero, ncf_id))
        
        # Actualizar pacientes a facturados y asignar el médico que factura
        cursor.execute(f'''
            UPDATE facturas_detalle 
            SET factura_id = %s, estado = 'facturado', medico_id = %s
            WHERE id IN ({placeholders})
        ''', [factura_id, medico_id] + ids_list)
        
        conn.commit()

        # ===== DGII e-CF (Fase B): emitir si hay certificado =====
        try:
            from dgii.emitter import dgii_emitir_habilitado, emitir_ecf_para_factura
            if dgii_emitir_habilitado():
                _ensure_facturacion_schema()
                dgii_cfg = _dgii_get_config(conn) or {}
                if dgii_cfg.get('cert_path') and dgii_cfg.get('passphrase_encrypted'):
                    ars_row = conn.execute('SELECT * FROM ars WHERE id = %s', (ars_id,)).fetchone()
                    ncf_row = dict(ncf) if not isinstance(ncf, dict) else ncf
                    items_ecf = []
                    for p in pacientes:
                        pd = dict(p) if not isinstance(p, dict) else p
                        items_ecf.append({
                            'nombre': pd.get('nombre_paciente') or pd.get('servicio') or 'Servicio medico',
                            'monto': pd.get('monto') or 0,
                        })
                    venc_ecf = _dgii_fecha_vencimiento_efectiva(conn, dgii_cfg)
                    dgii_cfg['fecha_vencimiento_secuencia'] = venc_ecf
                    ecf_result = emitir_ecf_para_factura(
                        cfg=dgii_cfg,
                        factura_id=factura_id,
                        ncf_row=ncf_row,
                        ncf_completo=ncf_completo,
                        fecha_factura=fecha_factura,
                        ars_row=dict(ars_row) if ars_row else {},
                        items=items_ecf,
                        monto_total=total,
                        fecha_vencimiento_secuencia=venc_ecf,
                    )
                    try:
                        conn.execute('''
                            INSERT INTO ecf_envios
                                (factura_id, tipoe_cf, encf, track_id, codigo_seguridad, ambiente,
                                 estado, error_text, respuesta_json, xml_firmado)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ''', (
                            factura_id,
                            ecf_result.get('tipoe_cf'),
                            ecf_result.get('encf'),
                            ecf_result.get('track_id'),
                            ecf_result.get('codigo_seguridad'),
                            ecf_result.get('ambiente'),
                            ecf_result.get('estado') or ('ERROR' if not ecf_result.get('ok') else 'ENVIADO'),
                            ecf_result.get('error'),
                            json.dumps(ecf_result.get('respuesta') or {}, ensure_ascii=False, default=str),
                            ecf_result.get('xml_signed'),
                        ))
                        conn.commit()
                    except Exception as e_save:
                        print(f"⚠️ No se pudo guardar ecf_envios: {e_save}")
                    if ecf_result.get('ok'):
                        venc_msg = ecf_result.get('fecha_vencimiento_secuencia') or ''
                        flash(
                            f"e-CF enviado a DGII · eNCF {ecf_result.get('encf')} · "
                            f"TrackId {ecf_result.get('track_id')} · Estado: {ecf_result.get('estado')}"
                            + (f" · Venc. secuencia: {venc_msg}" if venc_msg else ""),
                            'success',
                        )
                    elif not ecf_result.get('skipped'):
                        flash(f"Factura guardada, pero e-CF DGII falló: {ecf_result.get('error')}", 'warning')
        except Exception as e_dgii:
            print(f"⚠️ Emisión e-CF DGII: {e_dgii}")
            flash(f'Factura guardada. e-CF no enviado: {e_dgii}', 'warning')
        
        # Generar PDF si ReportLab está disponible
        if REPORTLAB_AVAILABLE:
            # Obtener datos completos para el PDF (usando el médico que factura)
            pacientes_pdf = conn.execute(f'''
                SELECT fd.*, 
                       m.nombre as medico_nombre, 
                       m.especialidad as medico_especialidad,
                       m.cedula as medico_cedula,
                       m.exequatur as medico_exequatur,
                       a.nombre_ars, a.rnc as ars_rnc,
                       ca.codigo_ars as codigo_ars
                FROM facturas_detalle fd
                JOIN medicos m ON m.id = %s
                JOIN ars a ON fd.ars_id = a.id
                LEFT JOIN codigo_ars ca ON ca.medico_id = m.id AND ca.ars_id = a.id
                WHERE fd.id IN ({placeholders})
            ''', [medico_id] + ids_list).fetchall()
            
            # Obtener datos del NCF
            ncf_data = conn.execute('SELECT fecha_fin, tipo FROM ncf WHERE id = %s', (ncf_id,)).fetchone()
            
            # Obtener centro médico por defecto del médico
            centro_defecto = conn.execute('''
                SELECT c.nombre, c.direccion
                FROM medico_centro mc
                JOIN centros_medicos c ON mc.centro_id = c.id
                WHERE mc.medico_id = %s AND mc.es_defecto = 1 AND mc.activo = 1 AND c.activo = 1
                LIMIT 1
            ''', (medico_factura_id,)).fetchone()
            
            # Si no hay centro por defecto, buscar el primero disponible
            if not centro_defecto:
                centro_defecto = conn.execute('''
                    SELECT c.nombre, c.direccion
                    FROM medico_centro mc
                    JOIN centros_medicos c ON mc.centro_id = c.id
                    WHERE mc.medico_id = %s AND mc.activo = 1 AND c.activo = 1
                    LIMIT 1
                ''', (medico_factura_id,)).fetchone()
            
            # Generar PDF
            pdf_buffer = generar_pdf_factura(factura_id, ncf_completo, fecha_factura, pacientes_pdf, total, ncf_data, centro_defecto)
            
            # Enviar por email si hay email del médico (de manera asíncrona)
            if medico_email:
                # Crear copia del buffer para el thread
                email_pdf_buffer = BytesIO(pdf_buffer.getvalue())
                threading.Thread(target=enviar_email_factura, args=(medico_email, factura_id, ncf_completo, email_pdf_buffer, total)).start()
            
            conn.close()
            
            # En lugar de descargar directamente, redirigir a ver factura con parámetro para mostrar modal de impresión
            flash(f'✅ Factura #{factura_id} generada exitosamente con NCF {ncf_completo} | {len(ids_list)} paciente(s) facturado(s)', 'success')
            return redirect(url_for('facturacion_ver_factura', factura_id=factura_id, mostrar_modal_imprimir=1))
        else:
            conn.close()
            flash(f'✅ Factura #{factura_id} generada exitosamente con NCF {ncf_completo} | {len(ids_list)} paciente(s) facturado(s)', 'success')
            return redirect(url_for('facturacion_historico'))
        
    except Exception as e:
        import traceback
        error_detallado = traceback.format_exc()
        print(f"❌ ERROR AL GENERAR FACTURA:\n{error_detallado}")
        if conn:
            conn.rollback()
            conn.close()
        flash(f'Error al generar factura: {str(e)}', 'error')
        return redirect(url_for('facturacion_generar'))

def generar_pdf_factura(factura_id, ncf, fecha, pacientes, total, ncf_data=None, centro_medico=None):
    """Generar PDF de la factura con el mismo formato de la vista previa."""
    from io import BytesIO
    from reportlab.lib.pagesizes import letter
    from reportlab.lib import colors
    from reportlab.lib.units import inch
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, Image, Flowable
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT, TA_LEFT
    
    ecf_timbre = None
    try:
        conn_qr = get_db_connection()
        try:
            ecf_timbre = _ecf_timbre_for_factura(conn_qr, factura_id)
        finally:
            conn_qr.close()
    except Exception as e_qr:
        print(f"⚠️ No se pudo cargar QR e-CF: {e_qr}")

    buffer = BytesIO()
    bottom = 158 if ecf_timbre else 70
    doc = SimpleDocTemplate(buffer, pagesize=letter, rightMargin=30, leftMargin=30, topMargin=25, bottomMargin=bottom)
    elements = []
    styles = getSampleStyleSheet()
    
    # Definir constante de paginación
    REGISTROS_POR_PAGINA = 20
    total_pacientes = len(pacientes)
    total_paginas_estimadas = (total_pacientes + REGISTROS_POR_PAGINA - 1) // REGISTROS_POR_PAGINA if total_pacientes > 0 else 1
    
    # Preparar datos del footer para el callback
    footer_data = {}
    if pacientes and len(pacientes) > 0:
        footer_data['medico_nombre'] = pacientes[0]['medico_nombre'] if 'medico_nombre' in pacientes[0].keys() else 'N/A'
        footer_data['medico_especialidad'] = pacientes[0]['medico_especialidad'] if 'medico_especialidad' in pacientes[0].keys() and pacientes[0]['medico_especialidad'] else ''
        footer_data['medico_cedula'] = pacientes[0]['medico_cedula'] if 'medico_cedula' in pacientes[0].keys() and pacientes[0]['medico_cedula'] else ''
        footer_data['medico_exequatur'] = pacientes[0]['medico_exequatur'] if 'medico_exequatur' in pacientes[0].keys() and pacientes[0]['medico_exequatur'] else ''
    
    # Agregar información del centro médico
    if centro_medico:
        footer_data['centro_nombre'] = centro_medico['nombre']
        footer_data['centro_direccion'] = centro_medico['direccion']
    else:
        # Fallback al texto original
        footer_data['centro_nombre'] = 'Centro Oriental de Ginecología y Obstetricia'
        footer_data['centro_direccion'] = 'Zona Oriental, República Dominicana'
    
    # Función para dibujar el footer solo en la última página
    def agregar_footer(canvas, doc):
        # Solo dibujar en la última página
        if doc.page != total_paginas_estimadas:
            return
        
        canvas.saveState()
        
        # QR DGII a la izquierda (RI e-CF); firma a la derecha
        firma_y = 110
        if ecf_timbre:
            try:
                from reportlab.lib.utils import ImageReader
                from dgii.qr import qr_png_bytes
                qr_img = ImageReader(BytesIO(qr_png_bytes(ecf_timbre["url"], scale=4)))
                qr_size = 78
                qr_x, qr_y = 40, 32
                canvas.drawImage(qr_img, qr_x, qr_y, width=qr_size, height=qr_size, mask='auto')
                canvas.setFont('Helvetica', 7)
                canvas.setFillColor(colors.black)
                line_y = qr_y - 10
                if ecf_timbre.get('codigo_seguridad'):
                    canvas.drawString(
                        qr_x,
                        line_y,
                        f"Código de seguridad: {ecf_timbre['codigo_seguridad']}",
                    )
                    line_y -= 9
                if ecf_timbre.get('fecha_firma'):
                    canvas.drawString(
                        qr_x,
                        line_y,
                        f"Firma digital: {ecf_timbre['fecha_firma']}",
                    )
            except Exception as e_draw:
                print(f"⚠️ No se pudo dibujar QR e-CF: {e_draw}")
            firma_x_start = 340
        else:
            firma_x_start = 60
        firma_ancho = 200
        
        canvas.setStrokeColor(colors.black)
        canvas.setLineWidth(0.5)
        canvas.line(firma_x_start, firma_y, firma_x_start + firma_ancho, firma_y)
        
        canvas.setFont('Helvetica', 9)
        canvas.setFillColor(colors.black)
        canvas.drawString(firma_x_start, firma_y - 15, "Dra. Shirley Ramírez")
        
        # Footer centrado siempre al final de la página
        footer_y = 50  # 50 puntos desde el fondo
        
        if footer_data:
            # Línea 1: Nombre del médico (negrita)
            canvas.setFont('Helvetica-Bold', 8)
            canvas.setFillColor(colors.HexColor('#CEB0B7'))
            canvas.drawCentredString(letter[0]/2, footer_y + 20, footer_data.get('medico_nombre', ''))
            
            # Línea 2: Especialidad, Cédula y Exequátur
            canvas.setFont('Helvetica', 8)
            linea2 = footer_data.get('medico_especialidad', '')
            if footer_data.get('medico_cedula'):
                linea2 += f" | Cédula: {footer_data['medico_cedula']}"
            if footer_data.get('medico_exequatur'):
                linea2 += f" | EXEQUATUR: {footer_data['medico_exequatur']}"
            canvas.drawCentredString(letter[0]/2, footer_y + 10, linea2)
            
            # Línea 3: Centro Médico (dinámico)
            centro_texto = f"{footer_data.get('centro_nombre', '')}, {footer_data.get('centro_direccion', '')}"
            canvas.drawCentredString(letter[0]/2, footer_y, centro_texto)
        
        canvas.restoreState()
    
    # Función helper para formatear moneda
    def formato_moneda(valor):
        return "{:,.2f}".format(float(valor))

    class _InfoCard(Flowable):
        def __init__(self, html, width):
            Flowable.__init__(self)
            self.card_width = width
            self.inner = Paragraph(html, styles['Normal'])
            self.pad = 8
            self._ih = 0

        def wrap(self, aw, ah):
            _w, h = self.inner.wrap(self.card_width - 2 * self.pad, ah)
            self._ih = h
            self.width = self.card_width
            self.height = max(h + 2 * self.pad, 92)
            return self.width, self.height

        def draw(self):
            c = self.canv
            c.setStrokeColor(colors.HexColor('#CEB0B7'))
            c.setFillColor(colors.HexColor('#F8F0F2'))
            c.setLineWidth(1.5)
            c.roundRect(0, 0, self.width, self.height, 8, fill=1, stroke=1)
            self.inner.drawOn(c, self.pad, self.height - self.pad - self._ih)

    ncf_tipo = ncf_data.get('tipo', 'CRÉDITO FISCAL') if ncf_data else 'CRÉDITO FISCAL'
    tipo_up = (ncf_tipo or '').upper()
    if 'GUBERNAMENTAL' in tipo_up:
        tipo_header = 'GUBERNAMENTAL'
    elif 'FISCAL' in tipo_up:
        tipo_header = 'CRÉDITO FISCAL'
    else:
        tipo_header = ncf_tipo or 'NCF'
    
    # Header compacto: Logo a la izquierda, FACTURA en el centro
    logo_path = os.path.join('static', 'logos', 'logo-dra-shirley.png')
    if os.path.exists(logo_path):
        header_data = [[
            Image(logo_path, width=1*inch, height=1*inch),
            Paragraph(
                f"<para align='center'><b><font size='20' color='#CEB0B7'>FACTURA</font></b>"
                f"<br/><font size='8' color='#ACACAD'>{tipo_header}</font></para>",
                styles['Normal'],
            ),
            ''
        ]]
        header_table = Table(header_data, colWidths=[1.2*inch, 5.7*inch, 1.2*inch])
        header_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('ALIGN', (0, 0), (0, 0), 'LEFT'),
            ('ALIGN', (1, 0), (1, 0), 'CENTER'),
        ]))
        elements.append(header_table)
        elements.append(Spacer(1, 0.15*inch))
    else:
        # Si no hay logo, solo título centrado
        title_style = ParagraphStyle('CustomTitle', parent=styles['Heading1'], fontSize=18,
                                     textColor=colors.HexColor('#CEB0B7'), alignment=TA_CENTER, spaceAfter=8)
        elements.append(Paragraph("FACTURA", title_style))
        elements.append(Spacer(1, 0.2*inch))
    
    # Información en 3 columnas (como el HTML)
    if pacientes and len(pacientes) > 0:
        # Extraer datos dinámicos
        ars_nombre = pacientes[0].get('nombre_ars', 'N/A')
        ars_rnc = pacientes[0].get('ars_rnc', 'N/A')
        es_senasa = 'SENASA' in (str(ars_nombre or '')).upper()
        medico_nombre = pacientes[0].get('medico_nombre', 'N/A')
        medico_especialidad = pacientes[0].get('medico_especialidad', 'N/A')
        codigo_ars = pacientes[0].get('codigo_ars', 'N/A')
        medico_cedula = pacientes[0].get('medico_cedula', '')
        medico_exequatur = pacientes[0].get('medico_exequatur', '')
        ncf_fecha_fin = ncf_data.get('fecha_fin', '') if ncf_data else ''
        
        regimen_line = "<br/><font size='9' color='#666666'><b>REGIMEN CONTRIBUTIVO</b></font>" if es_senasa else ""
        col1_text = (
            f"<font color='#B89BA3' size='8'><b>INFORMACIÓN DE FACTURA</b></font><br/>"
            f"<font size='9'><b>Fecha:</b> {formato_fecha_pdf(fecha)}<br/>"
            f"<b>Cliente (ARS):</b> {ars_nombre}{regimen_line}<br/>"
            f"<b>RNC:</b> {ars_rnc}</font>"
        )
        ncf_mostrar = ncf
        col2_text = (
            f"<font color='#B89BA3' size='8'><b>NCF</b></font><br/>"
            f"<font size='11' color='#CEB0B7'><b>{ncf_mostrar}</b></font><br/>"
            f"<font size='9'><b>Tipo:</b> {ncf_tipo}"
        )
        if ncf_fecha_fin:
            col2_text += f"<br/><b>Válido hasta:</b> {formato_fecha_pdf(ncf_fecha_fin)}"
        col2_text += "</font>"
        col3_text = (
            f"<font color='#B89BA3' size='8'><b>INFORMACIÓN DEL MÉDICO</b></font><br/>"
            f"<font size='9'><b>Médico:</b> {medico_nombre}<br/>"
            f"<font color='#666666'>{medico_especialidad}</font><br/>"
            f"<b>Cédula:</b> {medico_cedula or '—'}"
        )
        if medico_exequatur:
            col3_text += f"<br/><b>Exequátur:</b> {medico_exequatur}"
        col3_text += "</font>"

        ancho_tabla = 8.1 * inch
        gap_cards = 0.12 * inch
        ancho_card = (ancho_tabla - 2 * gap_cards) / 3.0
        info_table = Table(
            [[
                _InfoCard(col1_text, ancho_card),
                '',
                _InfoCard(col2_text, ancho_card),
                '',
                _InfoCard(col3_text, ancho_card),
            ]],
            colWidths=[ancho_card, gap_cards, ancho_card, gap_cards, ancho_card],
        )
        info_table.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('LEFTPADDING', (0, 0), (-1, -1), 0),
            ('RIGHTPADDING', (0, 0), (-1, -1), 0),
            ('TOPPADDING', (0, 0), (-1, -1), 0),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
        ]))
        elements.append(info_table)
        elements.append(Spacer(1, 0.2*inch))
    
    # Tabla de pacientes con paginación (20 registros por página)
    REGISTROS_POR_PAGINA = 20
    total_pacientes = len(pacientes)
    total_paginas = (total_pacientes + REGISTROS_POR_PAGINA - 1) // REGISTROS_POR_PAGINA  # Redondear hacia arriba
    
    for pagina in range(total_paginas):
        inicio = pagina * REGISTROS_POR_PAGINA
        fin = min(inicio + REGISTROS_POR_PAGINA, total_pacientes)
        pacientes_pagina = pacientes[inicio:fin]
        
        # Encabezado de la tabla
        data = [['No.', 'NOMBRES PACIENTE', 'NSS/CONTRATO', 'FECHA', 'AUTORIZACIÓN', 'SERVICIO', 'V/UNITARIO']]
        
        # Agregar pacientes de esta página
        for idx, p in enumerate(pacientes_pagina, inicio + 1):
            data.append([
                str(idx),
                p['nombre_paciente'],
                p['nss'],
                formato_fecha_pdf(p['fecha_servicio']),
                p['autorizacion'],
                p['descripcion_servicio'],
                formato_moneda(p['monto'])
            ])
        
        table = Table(data, colWidths=[0.5*inch, 2*inch, 1.3*inch, 0.8*inch, 1*inch, 1.5*inch, 1*inch])
        
        # Estilos base de la tabla
        table_style = [
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#CEB0B7')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, 0), 9),
            ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
            ('BACKGROUND', (0, 1), (-1, -1), colors.white),
            ('FONTSIZE', (0, 1), (-1, -1), 8),
            # Alineaciones específicas por columna
            ('ALIGN', (0, 1), (0, -1), 'CENTER'),  # No. centrado
            ('ALIGN', (1, 1), (1, -1), 'LEFT'),    # NOMBRES PACIENTE a la izquierda
            ('ALIGN', (2, 1), (2, -1), 'LEFT'),    # NSS/CONTRATO a la izquierda
            ('ALIGN', (3, 1), (3, -1), 'CENTER'),  # FECHA centrado
            ('ALIGN', (4, 1), (4, -1), 'CENTER'),  # AUTORIZACIÓN centrado
            ('ALIGN', (5, 1), (5, -1), 'LEFT'),    # SERVICIO a la izquierda
            ('ALIGN', (6, 1), (6, -1), 'RIGHT'),   # V/UNITARIO a la derecha
        ]
        
        table_style.append(('GRID', (0, 0), (-1, -1), 0.5, colors.grey))
        
        table.setStyle(TableStyle(table_style))
        elements.append(table)

        if pagina == total_paginas - 1:
            elements.append(Spacer(1, 0.25 * inch))
            tot_style = ParagraphStyle(
                'TotLabel', parent=styles['Normal'], alignment=TA_RIGHT, fontSize=10, textColor=colors.HexColor('#666666')
            )
            tot_val = ParagraphStyle(
                'TotVal', parent=styles['Normal'], alignment=TA_RIGHT, fontSize=10, textColor=colors.HexColor('#666666')
            )
            tot_big = ParagraphStyle(
                'TotBig', parent=styles['Normal'], alignment=TA_RIGHT, fontSize=14,
                textColor=colors.HexColor('#CEB0B7'), fontName='Helvetica-Bold'
            )
            tot_data = [
                [Paragraph('<b>SUB-TOTAL:</b>', tot_style), Paragraph(formato_moneda(total), tot_val)],
                [Paragraph('<b>ITBIS:</b>', tot_style), Paragraph('*E', tot_val)],
                [Paragraph('<b>TOTAL:</b>', tot_big), Paragraph(f'<b>{formato_moneda(total)}</b>', tot_big)],
            ]
            tot_table = Table(tot_data, colWidths=[6.1 * inch, 2.0 * inch])
            tot_table.setStyle(TableStyle([
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('TOPPADDING', (0, 0), (-1, -1), 4),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
                ('LINEABOVE', (0, 2), (-1, 2), 1.5, colors.HexColor('#CEB0B7')),
                ('TOPPADDING', (0, 2), (-1, 2), 10),
            ]))
            elements.append(tot_table)
        
        # Agregar página nueva si no es la última página
        if pagina < total_paginas - 1:
            from reportlab.platypus import PageBreak
            elements.append(PageBreak())
            # Repetir el encabezado de la factura en la siguiente página
            elements.append(Spacer(1, 0.3*inch))
            continue_style = ParagraphStyle('Continue', parent=styles['Normal'], fontSize=10,
                                          textColor=colors.HexColor('#CEB0B7'), alignment=TA_CENTER, fontName='Helvetica-Bold')
            elements.append(Paragraph(f"FACTURA {ncf} - Página {pagina + 2} de {total_paginas}", continue_style))
            elements.append(Spacer(1, 0.2*inch))
    
    # El footer ahora se dibuja automáticamente al final de cada página mediante el callback
    doc.build(elements, onFirstPage=agregar_footer, onLaterPages=agregar_footer)
    buffer.seek(0)
    return buffer


def generar_pdf_nota_credito(nota, lineas, total, ncf_data=None, centro_medico=None, ecf_timbre=None):
    """PDF de nota de crédito con el mismo estilo que la factura."""
    from io import BytesIO
    from reportlab.lib.pagesizes import letter
    from reportlab.lib import colors
    from reportlab.lib.units import inch
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, Image
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT
    from reportlab.platypus import Flowable

    nota = dict(nota) if nota else {}
    lineas = [dict(x) for x in (lineas or [])]
    buffer = BytesIO()
    bottom = 158 if ecf_timbre else 70
    doc = SimpleDocTemplate(
        buffer, pagesize=letter, rightMargin=30, leftMargin=30, topMargin=25, bottomMargin=bottom
    )
    elements = []
    styles = getSampleStyleSheet()

    medico_nombre = nota.get('medico_nombre') or 'Dra. Shirley Ramírez'
    medico_esp = nota.get('medico_especialidad') or ''
    medico_ced = nota.get('medico_cedula') or ''
    medico_exe = nota.get('medico_exequatur') or ''
    if centro_medico:
        centro_nombre = centro_medico.get('nombre') or ''
        centro_dir = centro_medico.get('direccion') or ''
    else:
        centro_nombre = 'Centro Oriental de Ginecología y Obstetricia'
        centro_dir = 'Zona Oriental, República Dominicana'

    def agregar_footer(canvas, doc_obj):
        canvas.saveState()
        firma_y = 110
        if ecf_timbre:
            try:
                from reportlab.lib.utils import ImageReader
                from dgii.qr import qr_png_bytes
                qr_img = ImageReader(BytesIO(qr_png_bytes(ecf_timbre['url'], scale=4)))
                qr_size = 78
                qr_x, qr_y = 40, 32
                canvas.drawImage(qr_img, qr_x, qr_y, width=qr_size, height=qr_size, mask='auto')
                canvas.setFont('Helvetica', 7)
                canvas.setFillColor(colors.black)
                line_y = qr_y - 10
                if ecf_timbre.get('codigo_seguridad'):
                    canvas.drawString(qr_x, line_y, f"Código de seguridad: {ecf_timbre['codigo_seguridad']}")
                    line_y -= 9
                if ecf_timbre.get('fecha_firma'):
                    canvas.drawString(qr_x, line_y, f"Firma digital: {ecf_timbre['fecha_firma']}")
            except Exception as e_draw:
                print(f"⚠️ No se pudo dibujar QR NC: {e_draw}")
            firma_x_start = 340
        else:
            firma_x_start = 60
        firma_ancho = 200
        canvas.setStrokeColor(colors.black)
        canvas.setLineWidth(0.5)
        canvas.line(firma_x_start, firma_y, firma_x_start + firma_ancho, firma_y)
        canvas.setFont('Helvetica', 9)
        canvas.drawString(firma_x_start, firma_y - 15, 'Dra. Shirley Ramírez')
        footer_y = 50
        canvas.setFont('Helvetica-Bold', 8)
        canvas.setFillColor(colors.HexColor('#CEB0B7'))
        canvas.drawCentredString(letter[0] / 2, footer_y + 20, medico_nombre)
        canvas.setFont('Helvetica', 8)
        linea2 = medico_esp
        if medico_ced:
            linea2 += f' | Cédula: {medico_ced}'
        if medico_exe:
            linea2 += f' | EXEQUATUR: {medico_exe}'
        canvas.drawCentredString(letter[0] / 2, footer_y + 10, linea2)
        canvas.drawCentredString(letter[0] / 2, footer_y, f'{centro_nombre}, {centro_dir}')
        canvas.restoreState()

    def formato_moneda(valor):
        return '{:,.2f}'.format(float(valor))

    class _InfoCard(Flowable):
        def __init__(self, html, width):
            Flowable.__init__(self)
            self.card_width = width
            self.inner = Paragraph(html, styles['Normal'])
            self.pad = 8
            self._ih = 0

        def wrap(self, aw, ah):
            _w, h = self.inner.wrap(self.card_width - 2 * self.pad, ah)
            self._ih = h
            self.width = self.card_width
            self.height = max(h + 2 * self.pad, 92)
            return self.width, self.height

        def draw(self):
            c = self.canv
            c.setStrokeColor(colors.HexColor('#CEB0B7'))
            c.setFillColor(colors.HexColor('#F8F0F2'))
            c.setLineWidth(1.5)
            c.roundRect(0, 0, self.width, self.height, 8, fill=1, stroke=1)
            self.inner.drawOn(c, self.pad, self.height - self.pad - self._ih)

    ncf_numero = nota.get('ncf_numero') or '—'
    ncf_tipo = (ncf_data.get('tipo') if ncf_data else '') or (
        'NOTAS DE CREDITO ELECTRONICA' if nota.get('emision_tipo') == 'ECF' else 'NOTAS DE CREDITO PAPEL'
    )
    subtipo = 'NOTA DE CRÉDITO ELECTRÓNICA' if nota.get('emision_tipo') == 'ECF' else 'NOTA DE CRÉDITO'

    logo_path = os.path.join('static', 'logos', 'logo-dra-shirley.png')
    if os.path.exists(logo_path):
        header_data = [[
            Image(logo_path, width=1 * inch, height=1 * inch),
            Paragraph(
                f"<para align='center'><b><font size='18' color='#CEB0B7'>NOTA DE CRÉDITO</font></b>"
                f"<br/><font size='8' color='#ACACAD'>{subtipo}</font></para>",
                styles['Normal'],
            ),
            '',
        ]]
        header_table = Table(header_data, colWidths=[1.2 * inch, 5.7 * inch, 1.2 * inch])
        header_table.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('ALIGN', (0, 0), (0, 0), 'LEFT'),
            ('ALIGN', (1, 0), (1, 0), 'CENTER'),
        ]))
        elements.append(header_table)
        elements.append(Spacer(1, 0.15 * inch))
    else:
        title_style = ParagraphStyle(
            'NcTitle', parent=styles['Heading1'], fontSize=18,
            textColor=colors.HexColor('#CEB0B7'), alignment=TA_CENTER, spaceAfter=8,
        )
        elements.append(Paragraph('NOTA DE CRÉDITO', title_style))
        elements.append(Spacer(1, 0.2 * inch))

    ars_nombre = nota.get('nombre_ars') or 'N/A'
    ars_rnc = nota.get('ars_rnc') or 'N/A'
    es_senasa = 'SENASA' in str(ars_nombre).upper()
    regimen_line = '<br/><font size="9" color="#666666"><b>REGIMEN CONTRIBUTIVO</b></font>' if es_senasa else ''
    ref_ncf = nota.get('factura_ncf') or '—'
    motivo = (nota.get('razon_modificacion') or '—').replace('&', '&amp;').replace('<', '&lt;')
    cod_mod = _codigo_modificacion_etiqueta(nota.get('codigo_modificacion'))

    col1_text = (
        f"<font color='#B89BA3' size='8'><b>INFORMACIÓN</b></font><br/>"
        f"<font size='9'><b>Fecha:</b> {formato_fecha_pdf(nota.get('fecha_nota'))}<br/>"
        f"<b>Cliente (ARS):</b> {ars_nombre}{regimen_line}<br/>"
        f"<b>RNC:</b> {ars_rnc}<br/>"
        f"<b>Cód. modificación:</b> {cod_mod}<br/>"
        f"<b>Motivo:</b> {motivo}</font>"
    )
    col2_text = (
        f"<font color='#B89BA3' size='8'><b>NCF NOTA</b></font><br/>"
        f"<font size='11' color='#CEB0B7'><b>{ncf_numero}</b></font><br/>"
        f"<font size='9'><b>Tipo:</b> {ncf_tipo}<br/>"
        f"<b>Modifica NCF:</b> {ref_ncf}<br/>"
        f"<b>Factura #:</b> {nota.get('factura_id') or '—'}"
        f" · {formato_fecha_pdf(nota.get('fecha_factura'))}</font>"
    )
    if ncf_data and ncf_data.get('fecha_fin'):
        col2_text += f"<br/><font size='9'><b>Válido hasta:</b> {formato_fecha_pdf(ncf_data.get('fecha_fin'))}</font>"

    col3_text = (
        f"<font color='#B89BA3' size='8'><b>INFORMACIÓN DEL MÉDICO</b></font><br/>"
        f"<font size='9'><b>Médico:</b> {medico_nombre}<br/>"
        f"<font color='#666666'>{medico_esp}</font><br/>"
        f"<b>Cédula:</b> {medico_ced or '—'}"
    )
    if medico_exe:
        col3_text += f"<br/><b>Exequátur:</b> {medico_exe}"
    col3_text += '</font>'

    ancho_tabla = 8.1 * inch
    gap_cards = 0.12 * inch
    ancho_card = (ancho_tabla - 2 * gap_cards) / 3.0
    info_table = Table(
        [[
            _InfoCard(col1_text, ancho_card), '',
            _InfoCard(col2_text, ancho_card), '',
            _InfoCard(col3_text, ancho_card),
        ]],
        colWidths=[ancho_card, gap_cards, ancho_card, gap_cards, ancho_card],
    )
    info_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
    ]))
    elements.append(info_table)
    elements.append(Spacer(1, 0.2 * inch))

    data = [['No.', 'PACIENTE', 'FECHA SERV.', 'SERVICIO', 'MONTO ACREDITADO']]
    for idx, row in enumerate(lineas, 1):
        data.append([
            str(idx),
            row.get('nombre_paciente') or '—',
            formato_fecha_pdf(row.get('fecha_servicio')),
            row.get('descripcion_servicio') or '—',
            formato_moneda(row.get('monto') or 0),
        ])
    table = Table(data, colWidths=[0.45 * inch, 2.1 * inch, 0.95 * inch, 2.6 * inch, 1.1 * inch])
    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#CEB0B7')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 9),
        ('FONTSIZE', (0, 1), (-1, -1), 8),
        ('ALIGN', (1, 1), (1, -1), 'LEFT'),
        ('ALIGN', (3, 1), (3, -1), 'LEFT'),
        ('ALIGN', (4, 1), (4, -1), 'RIGHT'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
    ]))
    elements.append(table)
    elements.append(Spacer(1, 0.25 * inch))

    tot_style = ParagraphStyle(
        'TotLabel', parent=styles['Normal'], alignment=TA_RIGHT, fontSize=10, textColor=colors.HexColor('#666666')
    )
    tot_big = ParagraphStyle(
        'TotBig', parent=styles['Normal'], alignment=TA_RIGHT, fontSize=14,
        textColor=colors.HexColor('#CEB0B7'), fontName='Helvetica-Bold',
    )
    tot_data = [
        [Paragraph('<b>ITBIS:</b>', tot_style), Paragraph('*E', tot_style)],
        [Paragraph('<b>TOTAL ACREDITADO:</b>', tot_big), Paragraph(f'<b>{formato_moneda(total)}</b>', tot_big)],
    ]
    tot_table = Table(tot_data, colWidths=[6.1 * inch, 2.0 * inch])
    tot_table.setStyle(TableStyle([
        ('LINEABOVE', (0, 1), (-1, 1), 1.5, colors.HexColor('#CEB0B7')),
        ('TOPPADDING', (0, 1), (-1, 1), 10),
    ]))
    elements.append(tot_table)

    doc.build(elements, onFirstPage=agregar_footer, onLaterPages=agregar_footer)
    buffer.seek(0)
    return buffer


def generar_excel_factura(factura_id, ncf, fecha, pacientes, total, ncf_data=None, centro_medico=None, factura=None):
    """Generar Excel de la factura con el mismo formato que el PDF"""
    from io import BytesIO
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter
    
    # Crear workbook
    wb = Workbook()
    ws = wb.active
    ws.title = f"Factura {factura_id}"
    
    # Definir estilos
    header_font = Font(name='Arial', size=20, bold=True, color='000000')
    subtitle_font = Font(name='Arial', size=10, color='666666')
    section_font = Font(name='Arial', size=11, bold=True, color='B89BA3')
    bold_font = Font(name='Arial', size=10, bold=True)
    normal_font = Font(name='Arial', size=10)
    
    # Colores
    header_fill = PatternFill(start_color='CEB0B7', end_color='CEB0B7', fill_type='solid')
    info_fill = PatternFill(start_color='F2E2E6', end_color='F2E2E6', fill_type='solid')
    
    # Bordes
    thin_border = Border(
        left=Side(style='thin'),
        right=Side(style='thin'),
        top=Side(style='thin'),
        bottom=Side(style='thin')
    )
    
    # Alineaciones
    center_align = Alignment(horizontal='center', vertical='center')
    left_align = Alignment(horizontal='left', vertical='center')
    right_align = Alignment(horizontal='right', vertical='center')
    
    # HEADER: FACTURA
    row = 1
    ws.merge_cells(f'A{row}:G{row}')
    cell = ws[f'A{row}']
    cell.value = 'FACTURA'
    cell.font = header_font
    cell.alignment = center_align
    
    row += 1
    ws.merge_cells(f'A{row}:G{row}')
    cell = ws[f'A{row}']
    cell.value = f'CRÉDITO FISCAL #{factura_id}'
    cell.font = subtitle_font
    cell.alignment = center_align
    
    row += 2  # Espacio
    
    # INFORMACIÓN EN 3 COLUMNAS
    if pacientes and len(pacientes) > 0:
        # Extraer datos
        ars_nombre = pacientes[0].get('nombre_ars', 'N/A')
        ars_rnc = pacientes[0].get('ars_rnc', 'N/A')
        es_senasa = 'SENASA' in (str(ars_nombre or '')).upper()
        medico_nombre = pacientes[0].get('medico_nombre', 'N/A')
        medico_especialidad = pacientes[0].get('medico_especialidad', 'N/A')
        medico_cedula = pacientes[0].get('medico_cedula', 'N/A')
        medico_exequatur = pacientes[0].get('medico_exequatur', '')
        ncf_tipo = ncf_data.get('tipo', 'CRÉDITO FISCAL') if ncf_data else 'CRÉDITO FISCAL'
        ncf_fecha_fin = ncf_data.get('fecha_fin', '') if ncf_data else ''
        
        # Columna 1: Información de Factura
        ws.merge_cells(f'A{row}:B{row}')
        cell = ws[f'A{row}']
        cell.value = 'Información de Factura'
        cell.font = section_font
        cell.fill = info_fill
        cell.border = thin_border
        
        # Columna 2: NCF
        ws.merge_cells(f'C{row}:D{row}')
        cell = ws[f'C{row}']
        cell.value = 'NCF'
        cell.font = section_font
        cell.fill = info_fill
        cell.border = thin_border
        
        # Columna 3: Información del Médico
        ws.merge_cells(f'E{row}:G{row}')
        cell = ws[f'E{row}']
        cell.value = 'Información del Médico'
        cell.font = section_font
        cell.fill = info_fill
        cell.border = thin_border
        
        row += 1
        
        # Datos de columna 1
        col1_row_start = row
        ws.merge_cells(f'A{row}:B{row}')
        ws[f'A{row}'] = f'Fecha: {formato_fecha_pdf(fecha)}'
        ws[f'A{row}'].font = normal_font
        ws[f'A{row}'].border = thin_border
        row += 1
        
        ws.merge_cells(f'A{row}:B{row}')
        cliente_text = f'Cliente (ARS): {ars_nombre}'
        if es_senasa:
            cliente_text += '\nREGIMEN CONTRIBUTIVO'
        ws[f'A{row}'] = cliente_text
        ws[f'A{row}'].font = normal_font
        ws[f'A{row}'].border = thin_border
        ws[f'A{row}'].alignment = Alignment(wrap_text=True, horizontal='left', vertical='center')
        row += 1
        
        ws.merge_cells(f'A{row}:B{row}')
        ws[f'A{row}'] = f'RNC: {ars_rnc}'
        ws[f'A{row}'].font = normal_font
        ws[f'A{row}'].border = thin_border
        
        # Datos de columna 2 (NCF)
        row_ncf = col1_row_start
        ws.merge_cells(f'C{row_ncf}:D{row_ncf}')
        ws[f'C{row_ncf}'] = ncf
        ws[f'C{row_ncf}'].font = Font(name='Arial', size=12, bold=True, color='B89BA3')
        ws[f'C{row_ncf}'].border = thin_border
        row_ncf += 1
        
        ws.merge_cells(f'C{row_ncf}:D{row_ncf}')
        ws[f'C{row_ncf}'] = f'Tipo: {ncf_tipo}'
        ws[f'C{row_ncf}'].font = normal_font
        ws[f'C{row_ncf}'].border = thin_border
        row_ncf += 1
        
        if ncf_fecha_fin:
            ws.merge_cells(f'C{row_ncf}:D{row_ncf}')
            ws[f'C{row_ncf}'] = f'Válido hasta: {formato_fecha_pdf(ncf_fecha_fin)}'
            ws[f'C{row_ncf}'].font = normal_font
            ws[f'C{row_ncf}'].border = thin_border
        
        # Datos de columna 3 (Médico)
        row_med = col1_row_start
        ws.merge_cells(f'E{row_med}:G{row_med}')
        ws[f'E{row_med}'] = f'Médico: {medico_nombre}'
        ws[f'E{row_med}'].font = bold_font
        ws[f'E{row_med}'].border = thin_border
        row_med += 1
        
        ws.merge_cells(f'E{row_med}:G{row_med}')
        ws[f'E{row_med}'] = medico_especialidad
        ws[f'E{row_med}'].font = normal_font
        ws[f'E{row_med}'].border = thin_border
        row_med += 1
        
        ws.merge_cells(f'E{row_med}:G{row_med}')
        ws[f'E{row_med}'] = f'Cédula: {medico_cedula}'
        ws[f'E{row_med}'].font = normal_font
        ws[f'E{row_med}'].border = thin_border
        
        if medico_exequatur:
            row_med += 1
            ws.merge_cells(f'E{row_med}:G{row_med}')
            ws[f'E{row_med}'] = f'Exequátur: {medico_exequatur}'
            ws[f'E{row_med}'].font = normal_font
            ws[f'E{row_med}'].border = thin_border
        
        row += 3  # Espacio después de la info
    
    # TABLA DE PACIENTES
    headers = ['No.', 'NOMBRES PACIENTE', 'NSS/CONTRATO', 'FECHA', 'AUTORIZACIÓN', 'SERVICIO', 'V/UNITARIO']
    
    for col_idx, header in enumerate(headers, 1):
        cell = ws.cell(row=row, column=col_idx)
        cell.value = header
        cell.font = Font(name='Arial', size=10, bold=True, color='FFFFFF')
        cell.fill = header_fill
        cell.alignment = center_align
        cell.border = thin_border
    
    row += 1
    
    # Datos de pacientes
    for idx, paciente in enumerate(pacientes, 1):
        ws.cell(row=row, column=1, value=idx)
        ws.cell(row=row, column=2, value=paciente['nombre_paciente'])
        ws.cell(row=row, column=3, value=paciente['nss'])
        fecha_cell = ws.cell(row=row, column=4, value=formato_fecha_pdf(paciente['fecha_servicio']))
        fecha_cell.number_format = '@'
        ws.cell(row=row, column=5, value=paciente['autorizacion'])
        ws.cell(row=row, column=6, value=paciente['descripcion_servicio'])
        ws.cell(row=row, column=7, value=float(paciente['monto']))
        
        # Aplicar estilos
        for col_idx in range(1, 8):
            cell = ws.cell(row=row, column=col_idx)
            cell.font = normal_font
            cell.border = thin_border
            
            if col_idx == 1:
                cell.alignment = center_align
            elif col_idx == 7:
                cell.alignment = right_align
                cell.number_format = '"RD$"#,##0.00'
            else:
                cell.alignment = left_align
        
        row += 1
    
    row += 1  # Espacio antes de totales
    
    # TOTALES
    subtotal = total
    
    # SUB-TOTAL
    ws.merge_cells(f'F{row}:F{row}')
    cell = ws[f'F{row}']
    cell.value = 'SUB-TOTAL:'
    cell.font = bold_font
    cell.alignment = right_align
    
    cell = ws[f'G{row}']
    cell.value = float(subtotal)
    cell.font = bold_font
    cell.alignment = right_align
    cell.number_format = '"RD$"#,##0.00'
    
    row += 1
    
    # ITBIS
    ws.merge_cells(f'F{row}:F{row}')
    cell = ws[f'F{row}']
    cell.value = 'ITBIS:'
    cell.font = normal_font
    cell.alignment = right_align
    
    cell = ws[f'G{row}']
    cell.value = '*E'
    cell.font = normal_font
    cell.alignment = right_align
    
    row += 1
    
    # TOTAL
    ws.merge_cells(f'F{row}:F{row}')
    cell = ws[f'F{row}']
    cell.value = 'TOTAL:'
    cell.font = Font(name='Arial', size=12, bold=True)
    cell.alignment = right_align
    
    cell = ws[f'G{row}']
    cell.value = float(total)
    cell.font = Font(name='Arial', size=12, bold=True, color='B89BA3')
    cell.alignment = right_align
    cell.number_format = '"RD$"#,##0.00'
    
    row += 3  # Espacio
    
    # FOOTER
    if pacientes and len(pacientes) > 0:
        ws.merge_cells(f'A{row}:G{row}')
        cell = ws[f'A{row}']
        cell.value = medico_nombre
        cell.font = bold_font
        cell.alignment = center_align
        row += 1
        
        footer_text = medico_especialidad
        if medico_cedula:
            footer_text += f' | Cédula: {medico_cedula}'
        if medico_exequatur:
            footer_text += f' | EXEQUATUR: {medico_exequatur}'
        
        ws.merge_cells(f'A{row}:G{row}')
        cell = ws[f'A{row}']
        cell.value = footer_text
        cell.font = normal_font
        cell.alignment = center_align
        row += 1
        
        if centro_medico:
            centro_texto = f"{centro_medico['nombre']}, {centro_medico['direccion']}"
        else:
            centro_texto = 'Centro Oriental de Ginecología y Obstetricia, Zona Oriental, República Dominicana'
        
        ws.merge_cells(f'A{row}:G{row}')
        cell = ws[f'A{row}']
        cell.value = centro_texto
        cell.font = normal_font
        cell.alignment = center_align
    
    # Ajustar anchos de columna
    ws.column_dimensions['A'].width = 8
    ws.column_dimensions['B'].width = 25
    ws.column_dimensions['C'].width = 15
    ws.column_dimensions['D'].width = 12
    ws.column_dimensions['E'].width = 15
    ws.column_dimensions['F'].width = 30
    ws.column_dimensions['G'].width = 15
    
    # Guardar en buffer
    buffer = BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    return buffer

def enviar_email_factura(destinatario, factura_id, ncf, pdf_buffer, monto_total=0.00):
    """Enviar factura por email con template estandarizado usando SendGrid API"""
    try:
        if not EMAIL_CONFIGURED:
            print("\n⚠️  Email no configurado. La factura no se envió por correo.")
            return False
        
        # Usar template estandarizado
        html = template_factura(factura_id, ncf, monto_total)
        
        # Nombre del archivo
        filename = f'Factura_{ncf}_{factura_id}.pdf'
        
        # Enviar con SendGrid API
        success = send_email_api(
            to_email=destinatario,
            subject=f'💰 Factura #{factura_id} - NCF: {ncf}',
            html_content=html,
            attachment_data=pdf_buffer,
            attachment_filename=filename
        )
        
        if success:
            print("\n" + "=" * 60)
            print("✅ EMAIL CON FACTURA ENVIADO EXITOSAMENTE")
            print("=" * 60)
            print(f"📧 Destinatario: {destinatario}")
            print(f"📄 Factura: #{factura_id}")
            print(f"🔢 NCF: {ncf}")
            print(f"💰 Monto: ${monto_total:,.2f}")
            print("=" * 60 + "\n")
        
        return success
        
    except Exception as e:
        print("\n" + "=" * 60)
        print("❌ ERROR AL ENVIAR EMAIL CON FACTURA")
        print("=" * 60)
        print(f"Error: {e}")
        print("\nLa factura se generó correctamente y se descargó el PDF.")
        print("=" * 60 + "\n")
        return False

@app.route('/facturacion/historico')
@login_required
def facturacion_historico():
    """Histórico de facturas generadas con filtros"""
    try:
        conn = get_db_connection()
        
        # Obtener filtros
        ars_id = request.args.get('ars_id', type=int)
        medico_id = request.args.get('medico_id', type=int)
        ncf = request.args.get('ncf', '').strip()
        fecha_desde = request.args.get('fecha_desde')
        fecha_hasta = request.args.get('fecha_hasta')
        
        # Construir query con filtros
        query = '''
            SELECT f.*, a.nombre_ars, m.nombre as medico_nombre,
                   (SELECT COUNT(*) FROM facturas_detalle WHERE factura_id = f.id) as num_pacientes
            FROM facturas f
            JOIN ars a ON f.ars_id = a.id
            JOIN medicos m ON f.medico_id = m.id
            WHERE 1=1
        '''
        
        params = []
        
        if ars_id:
            query += ' AND f.ars_id = %s'
            params.append(ars_id)
        
        if medico_id:
            query += ' AND f.medico_id = %s'
            params.append(medico_id)
        
        if ncf:
            query += ' AND (f.ncf LIKE %s OR f.ncf_numero LIKE %s)'
            params.append(f'%{ncf}%')
            params.append(f'%{ncf}%')
        
        if fecha_desde:
            query += ' AND f.fecha_factura >= %s'
            params.append(fecha_desde)
        
        if fecha_hasta:
            query += ' AND f.fecha_factura <= %s'
            params.append(fecha_hasta)
        
        query += ' ORDER BY f.fecha_factura DESC, f.id DESC'
        
        facturas = conn.execute(query, params).fetchall()

        facturas_nc_ok = {}
        for fac in facturas:
            fid = fac['id']
            puede, _msg = _factura_puede_nota_credito(conn, fid)
            if puede:
                facturas_nc_ok[fid] = True
        
        # Obtener lista de ARS para el filtro
        ars_list = conn.execute('SELECT * FROM ars WHERE activo = 1 ORDER BY nombre_ars').fetchall()
        
        # Obtener lista de Médicos habilitados para facturar
        medicos_list = conn.execute('SELECT * FROM medicos WHERE activo = 1 AND factura = 1 ORDER BY nombre').fetchall()
        
        conn.close()
        
        return render_template('facturacion/historico.html',
                             facturas=facturas,
                             facturas_nc_ok=facturas_nc_ok,
                             ars_list=ars_list,
                             medicos_list=medicos_list,
                             ars_id_seleccionado=ars_id,
                             medico_id_seleccionado=medico_id,
                             ncf=ncf,
                             fecha_desde=fecha_desde,
                             fecha_hasta=fecha_hasta)
    except Exception as e:
        import traceback
        print(f"❌ ERROR EN HISTÓRICO DE FACTURAS:")
        print(traceback.format_exc())
        if 'conn' in locals():
            conn.close()
        flash(f'Error al cargar el histórico de facturas: {str(e)}', 'error')
        return redirect(url_for('facturacion_menu'))


@app.route('/facturacion/notas-credito')
@login_required
def facturacion_notas_credito_lista():
    """Listado de notas de crédito emitidas."""
    if current_user.perfil not in ('Administrador', 'Nivel 2', 'Registro de Facturas'):
        flash('No tienes permiso para notas de crédito.', 'warning')
        return redirect(url_for('facturacion_menu'))
    _ensure_facturacion_schema()
    conn = get_db_connection()
    notas = conn.execute(
        '''
        SELECT nc.*, f.ncf_numero AS factura_ncf, a.nombre_ars,
               e.encf AS encf_nc, e.estado AS ecf_estado
        FROM notas_credito nc
        JOIN facturas f ON f.id = nc.factura_id
        JOIN ars a ON a.id = f.ars_id
        LEFT JOIN ecf_envios e ON e.nota_credito_id = nc.id
        ORDER BY nc.fecha_nota DESC, nc.id DESC
        '''
    ).fetchall()
    conn.close()
    return render_template('facturacion/notas_credito_lista.html', notas=notas)


@app.route('/facturacion/nota-credito/<int:factura_id>', methods=['GET', 'POST'])
@login_required
def facturacion_nota_credito(factura_id):
    """Crear nota de crédito (parcial o total) sobre factura con e-CF."""
    import json
    from datetime import date

    if current_user.perfil not in ('Administrador', 'Nivel 2', 'Registro de Facturas'):
        flash('No tienes permiso para notas de crédito.', 'warning')
        return redirect(url_for('facturacion_historico'))

    _ensure_facturacion_schema()
    conn = get_db_connection()
    puede, nc_info = _factura_puede_nota_credito(conn, factura_id)
    if not puede:
        flash(str(nc_info), 'error')
        conn.close()
        return redirect(url_for('facturacion_historico'))

    nc_meta = nc_info if isinstance(nc_info, dict) else {}
    modo_nc = nc_meta.get('modo') or 'ecf'

    factura = conn.execute(
        '''
        SELECT f.*, a.nombre_ars, a.rnc AS ars_rnc, m.nombre AS medico_nombre
        FROM facturas f
        JOIN ars a ON f.ars_id = a.id
        JOIN medicos m ON f.medico_id = m.id
        WHERE f.id = %s
        ''',
        (factura_id,),
    ).fetchone()

    lineas = conn.execute(
        '''
        SELECT fd.*,
               (fd.monto - COALESCE((
                   SELECT SUM(ncd.monto) FROM notas_credito_detalle ncd
                   JOIN notas_credito nc ON nc.id = ncd.nota_credito_id AND nc.activo = 1
                   WHERE ncd.facturas_detalle_id = fd.id
               ), 0)) AS monto_pendiente
        FROM facturas_detalle fd
        WHERE fd.factura_id = %s AND fd.estado = 'facturado'
        ORDER BY fd.id
        ''',
        (factura_id,),
    ).fetchall()

    try:
        _ensure_ncf_notas_credito(conn)
        conn.commit()
    except Exception as e_nc:
        print(f"⚠️ No se pudo asegurar NCF B04/E34: {e_nc}")

    ncf_nc = _ncf_maestra_nota_credito(conn, modo_nc)
    if not ncf_nc:
        if modo_nc == 'papel':
            flash(
                'No hay secuencia NCF papel para nota de crédito (B04). Crea un NCF activo con prefijo B04 en Maestra NCF.',
                'error',
            )
        else:
            flash(
                'No hay secuencia NCF para nota de crédito electrónica (E34). Crea un NCF activo con prefijo E34 en Maestra NCF.',
                'error',
            )
        conn.close()
        return redirect(url_for('facturacion_ver_factura', factura_id=factura_id))

    if request.method == 'POST':
        razon = sanitize_input(request.form.get('razon_modificacion') or '', 250)
        if len(razon.strip()) < 5:
            flash('Escribe un motivo de al menos 5 caracteres.', 'error')
            conn.close()
            return redirect(url_for('facturacion_nota_credito', factura_id=factura_id))

        sel = request.form.getlist('linea_id')
        if not sel:
            flash('Selecciona al menos una línea a acreditar.', 'error')
            conn.close()
            return redirect(url_for('facturacion_nota_credito', factura_id=factura_id))

        items_nc = []
        total_nc = 0.0
        lineas_sel = []
        for lid in sel:
            lid = int(lid)
            row = conn.execute(
                'SELECT * FROM facturas_detalle WHERE id = %s AND factura_id = %s',
                (lid, factura_id),
            ).fetchone()
            if not row:
                continue
            pend = float(row['monto']) - _monto_acreditado_linea(conn, lid)
            pend = round(max(0.0, pend), 2)
            if pend <= 0:
                continue
            total_nc += pend
            lineas_sel.append((lid, pend, row))
            items_nc.append({
                'nombre': (row.get('descripcion_servicio') or row.get('nombre_paciente') or 'Servicio')[:80],
                'monto': pend,
            })

        if total_nc <= 0 or not lineas_sel:
            flash('No hay montos válidos para acreditar en las líneas seleccionadas.', 'error')
            conn.close()
            return redirect(url_for('facturacion_nota_credito', factura_id=factura_id))

        pend_factura = _monto_pendiente_acreditar_factura(conn, factura_id)
        if round(total_nc, 2) > round(pend_factura, 2) + 0.01:
            flash('El monto seleccionado supera el saldo pendiente de la factura.', 'error')
            conn.close()
            return redirect(url_for('facturacion_nota_credito', factura_id=factura_id))

        codigo_mod = 1 if abs(total_nc - pend_factura) < 0.02 else 3
        fecha_nota = date.today().isoformat()

        try:
            ncf_row = dict(ncf_nc) if not isinstance(ncf_nc, dict) else ncf_nc
            proximo, ncf_completo, _ = _next_unused_ncf(conn, ncf_row)
            quien = getattr(current_user, 'nombre', str(current_user.id))

            cur = conn.cursor()
            emision_tipo = 'PAPEL' if modo_nc == 'papel' else 'ECF'
            cur.execute(
                '''
                INSERT INTO notas_credito
                    (factura_id, ncf_id, ncf_numero, fecha_nota, codigo_modificacion,
                     razon_modificacion, total, emision_tipo, created_by)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ''',
                (
                    factura_id,
                    ncf_row['id'],
                    ncf_completo,
                    fecha_nota,
                    codigo_mod,
                    razon,
                    total_nc,
                    emision_tipo,
                    quien,
                ),
            )
            nota_id = cur.lastrowid
            for lid, monto, _row in lineas_sel:
                cur.execute(
                    '''
                    INSERT INTO notas_credito_detalle (nota_credito_id, facturas_detalle_id, monto)
                    VALUES (%s, %s, %s)
                    ''',
                    (nota_id, lid, monto),
                )
            cur.execute(
                'UPDATE ncf SET ultimo_numero = %s WHERE id = %s',
                (proximo, ncf_row['id']),
            )
            conn.commit()

            if modo_nc == 'papel':
                flash(
                    f'Nota de crédito #{nota_id} registrada · NCF {ncf_completo} · '
                    f'Factura referencia {nc_meta.get("ncf_modificado")}. '
                    f'Impresión / archivo fiscal en papel (sin envío e-CF).',
                    'success',
                )
            else:
                from dgii.emitter_nota_credito import emitir_ecf_nota_credito
                dgii_cfg = _dgii_get_config(conn) or {}
                ars_row = conn.execute('SELECT * FROM ars WHERE id = %s', (factura['ars_id'],)).fetchone()
                ecf_row = nc_meta.get('ecf') or {}
                ecf_result = emitir_ecf_nota_credito(
                    cfg=dgii_cfg,
                    nota_credito_id=nota_id,
                    ncf_row=ncf_row,
                    ncf_completo=ncf_completo,
                    fecha_nota=fecha_nota,
                    fecha_factura_original=factura['fecha_factura'],
                    encf_factura_original=ecf_row.get('encf') or nc_meta.get('ncf_modificado'),
                    ars_row=dict(ars_row) if ars_row else {},
                    items=items_nc,
                    monto_total=total_nc,
                    codigo_modificacion=codigo_mod,
                    razon_modificacion=razon,
                )
                try:
                    conn.execute(
                        '''
                        INSERT INTO ecf_envios
                            (factura_id, nota_credito_id, tipoe_cf, encf, track_id, codigo_seguridad,
                             ambiente, estado, error_text, respuesta_json, xml_firmado)
                        VALUES (NULL, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ''',
                        (
                            nota_id,
                            ecf_result.get('tipoe_cf'),
                            ecf_result.get('encf'),
                            ecf_result.get('track_id'),
                            ecf_result.get('codigo_seguridad'),
                            ecf_result.get('ambiente'),
                            ecf_result.get('estado') or ('ERROR' if not ecf_result.get('ok') else 'ENVIADO'),
                            ecf_result.get('error'),
                            json.dumps(ecf_result.get('respuesta') or {}, ensure_ascii=False, default=str),
                            ecf_result.get('xml_signed'),
                        ),
                    )
                    conn.commit()
                except Exception as e_save:
                    print(f"⚠️ ecf_envios nota credito: {e_save}")

                if ecf_result.get('ok'):
                    flash(
                        f"Nota de crédito #{nota_id} registrada · e-NCF {ecf_result.get('encf')} · "
                        f"TrackId {ecf_result.get('track_id')}",
                        'success',
                    )
                else:
                    flash(
                        f"Nota #{nota_id} guardada; e-CF DGII: {ecf_result.get('error') or 'revisar estado'}",
                        'warning',
                    )
            conn.close()
            return redirect(url_for('facturacion_nota_credito_ver', nota_id=nota_id))
        except Exception as e:
            try:
                conn.rollback()
            except Exception:
                pass
            flash(f'Error al crear nota de crédito: {e}', 'danger')
            conn.close()
            return redirect(url_for('facturacion_nota_credito', factura_id=factura_id))

    pendiente = _monto_pendiente_acreditar_factura(conn, factura_id)
    conn.close()
    ncf_ref = nc_meta.get('ncf_modificado') or ''
    return render_template(
        'facturacion/nota_credito_form.html',
        factura=factura,
        lineas=lineas,
        ncf_referencia=ncf_ref,
        modo_nc=modo_nc,
        pendiente=pendiente,
        ncf_nc=ncf_nc,
    )


@app.route('/facturacion/nota-credito/ver/<int:nota_id>')
@login_required
def facturacion_nota_credito_ver(nota_id):
    if current_user.perfil not in ('Administrador', 'Nivel 2', 'Registro de Facturas'):
        flash('No tienes permiso.', 'warning')
        return redirect(url_for('facturacion_menu'))
    _ensure_facturacion_schema()
    conn = get_db_connection()
    nota = conn.execute(
        '''
        SELECT nc.*, f.id AS factura_id, f.ncf_numero AS factura_ncf, f.fecha_factura, f.medico_id,
               a.nombre_ars, a.rnc AS ars_rnc,
               m.nombre AS medico_nombre, m.especialidad AS medico_especialidad,
               m.cedula AS medico_cedula, m.exequatur AS medico_exequatur,
               n.tipo AS ncf_tipo, n.prefijo AS ncf_prefijo, n.fecha_fin AS ncf_fecha_fin
        FROM notas_credito nc
        JOIN facturas f ON f.id = nc.factura_id
        JOIN ars a ON a.id = f.ars_id
        JOIN medicos m ON f.medico_id = m.id
        LEFT JOIN ncf n ON nc.ncf_id = n.id
        WHERE nc.id = %s
        ''',
        (nota_id,),
    ).fetchone()
    if not nota:
        conn.close()
        flash('Nota de crédito no encontrada.', 'error')
        return redirect(url_for('facturacion_notas_credito_lista'))
    detalle = conn.execute(
        '''
        SELECT ncd.monto, fd.nombre_paciente, fd.descripcion_servicio, fd.fecha_servicio
        FROM notas_credito_detalle ncd
        JOIN facturas_detalle fd ON fd.id = ncd.facturas_detalle_id
        WHERE ncd.nota_credito_id = %s
        ORDER BY fd.id
        ''',
        (nota_id,),
    ).fetchall()
    ecf = conn.execute(
        'SELECT * FROM ecf_envios WHERE nota_credito_id = %s ORDER BY id DESC LIMIT 1',
        (nota_id,),
    ).fetchone()
    centro_medico = _centro_medico_por_medico(conn, nota['medico_id'])
    ecf_timbre = _ecf_timbre_for_nota_credito(conn, nota_id)
    total = float(nota['total'] or 0)
    conn.close()
    return render_template(
        'facturacion/nota_credito_ver.html',
        nota=nota,
        detalle=detalle,
        ecf_envio=ecf,
        centro_medico=centro_medico,
        ecf_timbre=ecf_timbre,
        total=total,
        codigo_modificacion_etiqueta=_codigo_modificacion_etiqueta(nota.get('codigo_modificacion')),
    )


@app.route('/facturacion/nota-credito/pdf/<int:nota_id>')
@login_required
def facturacion_nota_credito_pdf(nota_id):
    """Descargar / imprimir PDF de nota de crédito."""
    if current_user.perfil not in ('Administrador', 'Nivel 2', 'Registro de Facturas'):
        flash('No tienes permiso.', 'warning')
        return redirect(url_for('facturacion_menu'))
    if not REPORTLAB_AVAILABLE:
        flash('No se puede generar el PDF. ReportLab no está disponible.', 'error')
        return redirect(url_for('facturacion_nota_credito_ver', nota_id=nota_id))
    conn = get_db_connection()
    try:
        nota = conn.execute(
            '''
            SELECT nc.*, f.id AS factura_id, f.ncf_numero AS factura_ncf, f.fecha_factura, f.medico_id,
                   a.nombre_ars, a.rnc AS ars_rnc,
                   m.nombre AS medico_nombre, m.especialidad AS medico_especialidad,
                   m.cedula AS medico_cedula, m.exequatur AS medico_exequatur
            FROM notas_credito nc
            JOIN facturas f ON f.id = nc.factura_id
            JOIN ars a ON a.id = f.ars_id
            JOIN medicos m ON f.medico_id = m.id
            WHERE nc.id = %s
            ''',
            (nota_id,),
        ).fetchone()
        if not nota:
            flash('Nota de crédito no encontrada.', 'error')
            return redirect(url_for('facturacion_notas_credito_lista'))
        lineas = conn.execute(
            '''
            SELECT ncd.monto, fd.nombre_paciente, fd.descripcion_servicio, fd.fecha_servicio
            FROM notas_credito_detalle ncd
            JOIN facturas_detalle fd ON fd.id = ncd.facturas_detalle_id
            WHERE ncd.nota_credito_id = %s
            ORDER BY fd.id
            ''',
            (nota_id,),
        ).fetchall()
        ncf_data = conn.execute(
            'SELECT tipo, fecha_fin FROM ncf WHERE id = %s',
            (nota['ncf_id'],),
        ).fetchone()
        centro_medico = _centro_medico_por_medico(conn, nota['medico_id'])
        ecf_timbre = _ecf_timbre_for_nota_credito(conn, nota_id)
        pdf_buffer = generar_pdf_nota_credito(
            nota,
            lineas,
            float(nota['total'] or 0),
            ncf_data=dict(ncf_data) if ncf_data else None,
            centro_medico=centro_medico,
            ecf_timbre=ecf_timbre,
        )
        ncf_safe = (nota.get('ncf_numero') or 'NC').replace(' ', '_')
        nombre_archivo = f'NotaCredito_{nota_id}_NCF_{ncf_safe}.pdf'
        return send_file(
            pdf_buffer,
            mimetype='application/pdf',
            as_attachment=True,
            download_name=nombre_archivo,
        )
    except Exception as e:
        print(f'❌ Error PDF nota de crédito: {e}')
        flash(f'Error al generar PDF: {e}', 'error')
        return redirect(url_for('facturacion_nota_credito_ver', nota_id=nota_id))
    finally:
        conn.close()


@app.route('/facturacion/nota-credito/ecf-qr/<int:nota_id>.png')
@login_required
def facturacion_nota_credito_ecf_qr(nota_id):
    """QR timbre DGII para nota de crédito electrónica."""
    conn = get_db_connection()
    try:
        timbre = _ecf_timbre_for_nota_credito(conn, nota_id)
    finally:
        conn.close()
    if not timbre or not timbre.get('url'):
        return ('', 404)
    from dgii.qr import qr_png_bytes
    from flask import Response
    return Response(qr_png_bytes(timbre['url'], scale=5), mimetype='image/png')


@app.route('/facturacion/anular-factura/<int:factura_id>', methods=['POST'])
@login_required
def facturacion_anular_factura(factura_id):
    """Anular factura: hasta 30 días normal; de 31 a 59 días solo con justificación."""
    from datetime import datetime

    if current_user.perfil not in ('Administrador', 'Nivel 2', 'Registro de Facturas'):
        flash('No tienes permiso para anular facturas.', 'warning')
        return redirect(url_for('facturacion_historico'))

    conn = get_db_connection()
    try:
        factura = conn.execute(
            'SELECT * FROM facturas WHERE id = %s AND activo = 1',
            (factura_id,),
        ).fetchone()
        if not factura:
            flash('Factura no encontrada o ya está anulada.', 'error')
            return redirect(url_for('facturacion_historico'))

        fecha_raw = factura.get('fecha_factura')
        try:
            if hasattr(fecha_raw, 'strftime'):
                fecha_factura = datetime(fecha_raw.year, fecha_raw.month, fecha_raw.day)
            else:
                fecha_factura = datetime.strptime(str(fecha_raw)[:10], '%Y-%m-%d')
        except Exception:
            flash('No se pudo validar la fecha de la factura.', 'error')
            return redirect(url_for('facturacion_historico'))

        dias = (datetime.now().date() - fecha_factura.date()).days
        justificacion = (request.form.get('justificacion') or '').strip()
        justificacion = re.sub(r'\s+', ' ', justificacion)[:500]

        if dias >= 60:
            flash(
                f'No se puede anular la factura #{factura_id}: han pasado {dias} días. '
                f'El límite excepcional es menor a 60 días.',
                'error',
            )
            return redirect(url_for('facturacion_historico'))

        fuera_de_plazo = dias > 30
        if fuera_de_plazo and len(justificacion) < 10:
            flash(
                f'La factura #{factura_id} tiene {dias} días. '
                f'Para anularla entre 31 y 59 días debes escribir una justificación (mínimo 10 caracteres).',
                'error',
            )
            return redirect(url_for('facturacion_historico'))

        # Los servicios vuelven a pendientes para poder facturarlos de nuevo
        conn.execute(
            '''
            UPDATE facturas_detalle
            SET factura_id = NULL, estado = 'pendiente'
            WHERE factura_id = %s
            ''',
            (factura_id,),
        )
        quien = getattr(current_user, 'nombre', current_user.id)
        if fuera_de_plazo:
            observacion = (
                f"Factura ANULADA/CANCELADA por {quien} "
                f"(excepción {dias} día(s), ventana 31-59). "
                f"Justificación: {justificacion}. Registro conservado."
            )
        else:
            observacion = (
                f"Factura ANULADA/CANCELADA por {quien} "
                f"(dentro de 30 días; {dias} día(s) desde emisión). Registro conservado."
            )
        conn.execute(
            '''
            UPDATE facturas
            SET activo = 0,
                observaciones = CONCAT(COALESCE(observaciones, ''), '\n[', NOW(), '] ', %s)
            WHERE id = %s
            ''',
            (observacion, factura_id),
        )
        conn.commit()
        flash(
            f'Factura #{factura_id} anulada. Queda en el histórico como cancelada; '
            f'los pacientes volvieron a pendientes.',
            'success',
        )
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        print(f"❌ Anular factura #{factura_id}: {e}")
        flash(f'Error al anular factura: {e}', 'danger')
    finally:
        conn.close()
    return redirect(url_for('facturacion_historico'))


# Compatibilidad: URL antigua de "eliminar" → anular
@app.route('/facturacion/eliminar-factura/<int:factura_id>', methods=['POST'])
@login_required
def facturacion_eliminar_factura(factura_id):
    return facturacion_anular_factura(factura_id)


@app.route('/facturacion/editar-factura/<int:factura_id>', methods=['GET', 'POST'])
@login_required
def facturacion_editar_factura(factura_id):
    """Editar factura existente - Solo si tiene menos de 30 días"""
    from datetime import datetime, timedelta
    
    conn = get_db_connection()
    
    # Obtener la factura
    factura = conn.execute('''
        SELECT f.*, a.nombre_ars, m.nombre as medico_nombre
        FROM facturas f
        JOIN ars a ON f.ars_id = a.id
        JOIN medicos m ON f.medico_id = m.id
        WHERE f.id = %s AND f.activo = 1
    ''', (factura_id,)).fetchone()
    
    if not factura:
        flash('Factura no encontrada', 'error')
        conn.close()
        return redirect(url_for('facturacion_historico'))
    
    # Validar que la factura tenga menos de 30 días
    fecha_factura = datetime.strptime(str(factura['fecha_factura']), '%Y-%m-%d')
    fecha_limite = fecha_factura + timedelta(days=30)
    fecha_actual = datetime.now()
    
    if fecha_actual > fecha_limite:
        dias_transcurridos = (fecha_actual - fecha_factura).days
        flash(f'⚠️ No se puede editar esta factura. Han transcurrido {dias_transcurridos} días desde su creación. El límite es 30 días.', 'error')
        conn.close()
        return redirect(url_for('facturacion_historico'))
    
    if request.method == 'POST':
        try:
            # Obtener los IDs de pacientes a agregar
            import json
            pacientes_agregar_ids = request.form.get('pacientes_agregar_ids', '[]')
            pacientes_agregar_list = json.loads(pacientes_agregar_ids)
            
            # Obtener los IDs de pacientes a eliminar
            pacientes_eliminar_ids = request.form.get('pacientes_eliminar_ids', '[]')
            pacientes_eliminar_list = json.loads(pacientes_eliminar_ids)
            
            print(f"📝 EDITAR FACTURA #{factura_id}")
            print(f"   Pacientes a agregar: {pacientes_agregar_list}")
            print(f"   Pacientes a eliminar: {pacientes_eliminar_list}")
            
            # AGREGAR PACIENTES NUEVOS
            if pacientes_agregar_list:
                placeholders = ','.join(['%s' for _ in pacientes_agregar_list])
                # Actualizar pacientes pendientes a facturados
                conn.execute(f'''
                    UPDATE facturas_detalle 
                    SET factura_id = %s, estado = 'facturado', medico_id = %s
                    WHERE id IN ({placeholders}) AND estado = 'pendiente'
                ''', [factura_id, factura['medico_id']] + pacientes_agregar_list)
                print(f"   ✅ {len(pacientes_agregar_list)} paciente(s) agregado(s)")
            
            # ELIMINAR PACIENTES DE LA FACTURA (regresar a pendiente)
            if pacientes_eliminar_list:
                placeholders = ','.join(['%s' for _ in pacientes_eliminar_list])
                conn.execute(f'''
                    UPDATE facturas_detalle 
                    SET factura_id = NULL, estado = 'pendiente', medico_id = NULL
                    WHERE id IN ({placeholders}) AND factura_id = %s
                ''', pacientes_eliminar_list + [factura_id])
                print(f"   ✅ {len(pacientes_eliminar_list)} paciente(s) eliminado(s)")
            
            # RECALCULAR TOTAL DE LA FACTURA
            total_result = conn.execute('''
                SELECT COALESCE(SUM(monto), 0) as total
                FROM facturas_detalle
                WHERE factura_id = %s AND estado = 'facturado'
            ''', (factura_id,)).fetchone()
            
            # Convertir a float para asegurar que se guarde correctamente
            nuevo_total = float(total_result['total']) if total_result['total'] else 0.0
            
            print(f"📊 RECALCULAR TOTAL - Factura #{factura_id}")
            print(f"   Total en DB (raw): {total_result['total']}")
            print(f"   Nuevo total convertido: RD${nuevo_total:,.2f}")
            
            # Actualizar el total en la factura
            conn.execute('''
                UPDATE facturas SET total = %s WHERE id = %s
            ''', (nuevo_total, factura_id))
            
            # Verificar que se actualizó correctamente
            verificacion = conn.execute('''
                SELECT total FROM facturas WHERE id = %s
            ''', (factura_id,)).fetchone()
            print(f"   Total en facturas después del UPDATE: {verificacion['total']}")
            print(f"   ✅ Total actualizado en base de datos")
            
            # REGISTRO DE AUDITORÍA
            observacion = f"Factura editada por {current_user.nombre}. "
            if pacientes_agregar_list:
                observacion += f"Agregados: {len(pacientes_agregar_list)} paciente(s). "
            if pacientes_eliminar_list:
                observacion += f"Eliminados: {len(pacientes_eliminar_list)} paciente(s). "
            observacion += f"Nuevo total: RD${nuevo_total:,.2f}"
            
            conn.execute('''
                UPDATE facturas 
                SET observaciones = CONCAT(COALESCE(observaciones, ''), '\n[', NOW(), '] ', %s)
                WHERE id = %s
            ''', (observacion, factura_id))
            
            # Hacer commit ANTES de cerrar la conexión
            conn.commit()
            print(f"   ✅ Commit realizado exitosamente")
            
            conn.close()
            
            flash(f'✅ Factura #{factura_id} actualizada exitosamente. Nuevo total: RD${nuevo_total:,.2f}', 'success')
            return redirect(url_for('facturacion_ver_factura', factura_id=factura_id))
            
        except Exception as e:
            print(f"❌ ERROR al editar factura: {str(e)}")
            import traceback
            traceback.print_exc()
            conn.rollback()
            conn.close()
            flash(f'Error al actualizar factura: {str(e)}', 'error')
            return redirect(url_for('facturacion_editar_factura', factura_id=factura_id))
    
    # GET: Mostrar formulario de edición
    
    # Verificar si la tabla servicios existe
    try:
        # En este sistema la maestra se llama tipos_servicios (no "servicios")
        conn.execute("SELECT 1 FROM tipos_servicios LIMIT 1")
        servicios_existe = True
    except:
        servicios_existe = False
    
    # Obtener pacientes actuales de la factura
    if servicios_existe:
        pacientes_factura = conn.execute('''
            SELECT fd.*, 
                   COALESCE(m.nombre, 'Sin médico') as medico_nombre,
                   COALESCE(ts.descripcion, fd.descripcion_servicio, 'N/A') as servicio_nombre
            FROM facturas_detalle fd
            LEFT JOIN medicos m ON fd.medico_consulta = m.id
            LEFT JOIN tipos_servicios ts ON fd.servicio_id = ts.id
            WHERE fd.factura_id = %s AND fd.estado = 'facturado'
            ORDER BY fd.fecha_servicio DESC
        ''', (factura_id,)).fetchall()
    else:
        pacientes_factura = conn.execute('''
            SELECT fd.*, 
                   COALESCE(m.nombre, 'Sin médico') as medico_nombre,
                   COALESCE(fd.descripcion_servicio, 'N/A') as servicio_nombre
            FROM facturas_detalle fd
            LEFT JOIN medicos m ON fd.medico_consulta = m.id
            WHERE fd.factura_id = %s AND fd.estado = 'facturado'
            ORDER BY fd.fecha_servicio DESC
        ''', (factura_id,)).fetchall()
    
    # Obtener pacientes pendientes del MISMO ARS (para agregar)
    if servicios_existe:
        pacientes_pendientes = conn.execute('''
            SELECT fd.*, 
                   COALESCE(m.nombre, 'Sin médico') as medico_nombre,
                   COALESCE(ts.descripcion, fd.descripcion_servicio, 'N/A') as servicio_nombre,
                   COALESCE(p.nombre, fd.nombre_paciente) as paciente_nombre_completo
            FROM facturas_detalle fd
            LEFT JOIN medicos m ON fd.medico_consulta = m.id
            LEFT JOIN tipos_servicios ts ON fd.servicio_id = ts.id
            LEFT JOIN pacientes p ON fd.paciente_id = p.id
            WHERE fd.estado = 'pendiente' AND fd.ars_id = %s
            ORDER BY fd.fecha_servicio DESC
        ''', (factura['ars_id'],)).fetchall()
    else:
        pacientes_pendientes = conn.execute('''
            SELECT fd.*, 
                   COALESCE(m.nombre, 'Sin médico') as medico_nombre,
                   COALESCE(fd.descripcion_servicio, 'N/A') as servicio_nombre,
                   COALESCE(p.nombre, fd.nombre_paciente) as paciente_nombre_completo
            FROM facturas_detalle fd
            LEFT JOIN medicos m ON fd.medico_consulta = m.id
            LEFT JOIN pacientes p ON fd.paciente_id = p.id
            WHERE fd.estado = 'pendiente' AND fd.ars_id = %s
            ORDER BY fd.fecha_servicio DESC
        ''', (factura['ars_id'],)).fetchall()
    
    conn.close()
    
    # Calcular días restantes
    dias_transcurridos = (fecha_actual - fecha_factura).days
    dias_restantes = 30 - dias_transcurridos
    
    return render_template('facturacion/editar_factura.html',
                         factura=factura,
                         pacientes_factura=pacientes_factura,
                         pacientes_pendientes=pacientes_pendientes,
                         dias_restantes=dias_restantes,
                         dias_transcurridos=dias_transcurridos)

@app.route('/facturacion/editar-factura/<int:factura_id>/actualizar-monto', methods=['POST'])
@login_required
def facturacion_actualizar_monto_detalle(factura_id):
    """Actualizar monto de una línea de factura sin salir de la pantalla de edición."""
    from datetime import datetime, timedelta

    data = request.get_json(silent=True) or {}
    detalle_id = data.get('detalle_id')
    monto_raw = data.get('monto')

    try:
        detalle_id = int(detalle_id)
        monto = float(str(monto_raw).replace(',', '').strip())
    except (TypeError, ValueError):
        return jsonify({'success': False, 'error': 'Monto inválido'}), 400

    if monto < 0:
        return jsonify({'success': False, 'error': 'El monto no puede ser negativo'}), 400

    conn = get_db_connection()
    try:
        factura = conn.execute(
            'SELECT id, fecha_factura FROM facturas WHERE id = %s AND activo = 1',
            (factura_id,)
        ).fetchone()
        if not factura:
            return jsonify({'success': False, 'error': 'Factura no encontrada'}), 404

        fecha_factura = datetime.strptime(str(factura['fecha_factura']), '%Y-%m-%d')
        if datetime.now() > fecha_factura + timedelta(days=30):
            return jsonify({'success': False, 'error': 'Esta factura ya no se puede editar (más de 30 días)'}), 403

        detalle = conn.execute('''
            SELECT id, monto FROM facturas_detalle
            WHERE id = %s AND factura_id = %s AND estado = 'facturado'
        ''', (detalle_id, factura_id)).fetchone()
        if not detalle:
            return jsonify({'success': False, 'error': 'Paciente no encontrado en esta factura'}), 404

        conn.execute('UPDATE facturas_detalle SET monto = %s WHERE id = %s', (monto, detalle_id))

        total_result = conn.execute('''
            SELECT COALESCE(SUM(monto), 0) as total
            FROM facturas_detalle
            WHERE factura_id = %s AND estado = 'facturado'
        ''', (factura_id,)).fetchone()
        nuevo_total = float(total_result['total']) if total_result['total'] else 0.0

        conn.execute('UPDATE facturas SET total = %s WHERE id = %s', (nuevo_total, factura_id))

        observacion = (
            f"Monto actualizado (detalle #{detalle_id}: "
            f"RD${float(detalle['monto']):,.2f} → RD${monto:,.2f}) "
            f"por {current_user.nombre}. Nuevo total: RD${nuevo_total:,.2f}"
        )
        conn.execute('''
            UPDATE facturas
            SET observaciones = CONCAT(COALESCE(observaciones, ''), '\n[', NOW(), '] ', %s)
            WHERE id = %s
        ''', (observacion, factura_id))

        conn.commit()

        return jsonify({
            'success': True,
            'monto': monto,
            'monto_formatted': f'RD$ {monto:,.2f}',
            'total': nuevo_total,
            'total_formatted': f'RD$ {nuevo_total:,.2f}',
        })
    except Exception as e:
        conn.rollback()
        print(f"❌ Error al actualizar monto: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500
    finally:
        conn.close()

@app.route('/facturacion/dashboard')
@login_required
def facturacion_dashboard():
    """Dashboard de indicadores de facturación - Administradores, Registro de Facturas y Nivel 2"""
    # Perfiles permitidos
    if current_user.perfil not in ['Administrador', 'Registro de Facturas', 'Nivel 2']:
        flash('No tienes permisos para acceder a esta sección', 'error')
        return redirect(url_for('facturacion_menu'))
    
    from datetime import datetime, timedelta, timezone
    
    # Calcular fechas por defecto: últimos 12 meses (zona horaria RD)
    tz_rd = timezone(timedelta(hours=-4))
    fecha_actual = datetime.now(tz_rd)
    fecha_hace_12_meses = fecha_actual - timedelta(days=365)
    
    # Obtener filtros de fecha (por defecto: últimos 12 meses)
    fecha_desde = request.args.get('fecha_desde', default=fecha_hace_12_meses.strftime('%Y-%m-%d'))
    fecha_hasta = request.args.get('fecha_hasta', default=fecha_actual.strftime('%Y-%m-%d'))
    
    # Obtener filtros de ARS y Médico (pueden ser múltiples)
    ars_ids = request.args.getlist('ars_id', type=int)  # Lista de ARS
    medico_factura_ids = request.args.getlist('medico_factura_id', type=int)  # Médicos que facturan
    medico_consulta_ids = request.args.getlist('medico_consulta_id', type=int)  # Médicos que atienden
    
    # Filtrar valores vacíos o None
    ars_ids = [id for id in ars_ids if id]
    medico_factura_ids = [id for id in medico_factura_ids if id]
    medico_consulta_ids = [id for id in medico_consulta_ids if id]
    
    # Si medico_consulta_ids está presente, ignorar medico_factura_ids (mutuamente excluyentes)
    if medico_consulta_ids:
        medico_factura_ids = []
    
    conn = get_db_connection()
    
    # Obtener listas para los filtros
    ars_list = conn.execute('SELECT * FROM ars WHERE activo = 1 ORDER BY nombre_ars').fetchall()
    medicos_factura_list = conn.execute('SELECT * FROM medicos WHERE activo = 1 AND factura = 1 ORDER BY nombre').fetchall()
    medicos_consulta_list = conn.execute('SELECT * FROM medicos WHERE activo = 1 ORDER BY nombre').fetchall()
    
    # Variables de control para el template
    es_administrador = current_user.perfil == 'Administrador'
    medico_usuario_id = None
    
    # Si es perfil "Registro de Facturas" o "Nivel 2", filtrar por médico con mismo email
    if current_user.perfil in ['Registro de Facturas', 'Nivel 2']:
        # Buscar médico con el mismo email del usuario
        medico_usuario = conn.execute(
            'SELECT * FROM medicos WHERE email = %s AND activo = 1',
            (current_user.email,)
        ).fetchone()
        
        if medico_usuario:
            medico_usuario_id = medico_usuario['id']
            # Filtrar lista de médicos consulta para solo mostrar el suyo
            medicos_consulta_list = [medico_usuario]
            # Forzar el filtro automáticamente si no hay selección
            if not medico_consulta_ids:
                medico_consulta_ids = [medico_usuario_id]
        else:
            # Si no encuentra su médico, mostrar mensaje y redirigir
            flash('No se encontró un médico asociado a tu cuenta. Contacta al administrador.', 'error')
            conn.close()
            return redirect(url_for('facturacion_menu'))
    
    # ==================== INDICADORES GENERALES ====================
    # Crear placeholders para reutilizar en todas las queries
    placeholders_ars = ','.join(['%s'] * len(ars_ids)) if ars_ids else ''
    placeholders_medicos_f = ','.join(['%s'] * len(medico_factura_ids)) if medico_factura_ids else ''
    placeholders_medicos_c = ','.join(['%s'] * len(medico_consulta_ids)) if medico_consulta_ids else ''
    
    # Total de facturas generadas (en el rango y filtros)
    # Si se filtra por medico_consulta, contar facturas distintas con esos médicos
    if medico_consulta_ids:
        # Contar facturas distintas que tienen esos médicos consulta
        query_facturas = '''
            SELECT COUNT(DISTINCT fd.factura_id) as total 
            FROM facturas_detalle fd
            JOIN facturas f ON fd.factura_id = f.id
            WHERE fd.activo = 1 
            AND f.fecha_factura BETWEEN %s AND %s
            AND fd.medico_consulta IN ({})
        '''.format(placeholders_medicos_c)
        params_facturas = [fecha_desde, fecha_hasta] + medico_consulta_ids
        
        if ars_ids:
            query_facturas += ' AND f.ars_id IN (' + placeholders_ars + ')'
            params_facturas.extend(ars_ids)
    else:
        # Contar facturas normalmente
        query_facturas = '''
            SELECT COUNT(*) as total FROM facturas 
            WHERE activo = 1 
            AND fecha_factura BETWEEN %s AND %s
        '''
        params_facturas = [fecha_desde, fecha_hasta]
        
        if ars_ids:
            query_facturas += ' AND ars_id IN (' + placeholders_ars + ')'
            params_facturas.extend(ars_ids)
        
        if medico_factura_ids:
            query_facturas += ' AND medico_id IN (' + placeholders_medicos_f + ')'
            params_facturas.extend(medico_factura_ids)
    
    total_facturas = conn.execute(query_facturas, params_facturas).fetchone()['total']
    
    # Total facturado (monto en el rango y filtros)
    if medico_consulta_ids:
        # Si filtramos por médicos consulta, sumar desde facturas_detalle
        query_monto = '''
            SELECT COALESCE(SUM(fd.monto), 0) as total 
            FROM facturas_detalle fd
            JOIN facturas f ON fd.factura_id = f.id
            WHERE fd.activo = 1 
            AND f.fecha_factura BETWEEN %s AND %s
            AND fd.medico_consulta IN (''' + ','.join(['%s'] * len(medico_consulta_ids)) + ''')
        '''
        params_monto = [fecha_desde, fecha_hasta] + medico_consulta_ids
        
        if ars_ids:
            query_monto += ' AND f.ars_id IN (' + placeholders_ars + ')'
            params_monto.extend(ars_ids)
    else:
        # Si no hay filtro de médico consulta, usar facturas normal
        query_monto = '''
            SELECT COALESCE(SUM(total), 0) as total FROM facturas 
            WHERE activo = 1 
            AND fecha_factura BETWEEN %s AND %s
        '''
        params_monto = [fecha_desde, fecha_hasta]
        
        if ars_ids:
            query_monto += ' AND ars_id IN (' + placeholders_ars + ')'
            params_monto.extend(ars_ids)
        
        if medico_factura_ids:
            query_monto += ' AND medico_id IN (' + placeholders_medicos_f + ')'
            params_monto.extend(medico_factura_ids)
    
    total_facturado = conn.execute(query_monto, params_monto).fetchone()['total']
    
    # ARS Pendientes por Facturar (nombres de ARS con pacientes pendientes y montos)
    query_ars_pendientes = '''
        SELECT a.id as ars_id, a.nombre_ars, COALESCE(SUM(fd.monto), 0) as monto_pendiente
        FROM facturas_detalle fd
        JOIN ars a ON fd.ars_id = a.id
        WHERE fd.estado = 'pendiente'
    '''
    params_ars_pendientes = []
    
    if ars_ids:
        query_ars_pendientes += ' AND fd.ars_id IN (' + placeholders_ars + ')'
        params_ars_pendientes.extend(ars_ids)
    
    if medico_factura_ids:
        query_ars_pendientes += ' AND fd.medico_id IN (' + placeholders_medicos_f + ')'
        params_ars_pendientes.extend(medico_factura_ids)
    
    if medico_consulta_ids:
        query_ars_pendientes += ' AND fd.medico_consulta IN (' + placeholders_medicos_c + ')'
        params_ars_pendientes.extend(medico_consulta_ids)
    
    query_ars_pendientes += ' GROUP BY a.id, a.nombre_ars ORDER BY monto_pendiente DESC, a.nombre_ars'
    
    try:
        ars_pendientes = conn.execute(query_ars_pendientes, params_ars_pendientes).fetchall()
        # Convertir a lista de diccionarios con id, nombre y monto
        ars_pendientes_detalle = []
        for row in ars_pendientes:
            try:
                ars_detalle = {
                    'id': row.get('ars_id') or row.get('id', 0),
                    'nombre': row.get('nombre_ars', 'N/A'),
                    'monto': row.get('monto_pendiente', 0)
                }
                ars_pendientes_detalle.append(ars_detalle)
            except Exception as e:
                print(f"⚠️ Error procesando ARS: {e}")
                continue
    except Exception as e:
        print(f"❌ Error en query ARS pendientes: {e}")
        import traceback
        traceback.print_exc()
        # Fallback: lista vacía
        ars_pendientes_detalle = []
    
    # Monto total pendiente por facturar (suma de todos los costos de servicios pendientes)
    query_monto_pendiente = '''
        SELECT COALESCE(SUM(fd.monto), 0) as total 
        FROM facturas_detalle fd
        WHERE fd.estado = 'pendiente'
    '''
    params_monto_pendiente = []
    
    if ars_ids:
        query_monto_pendiente += ' AND fd.ars_id IN (' + placeholders_ars + ')'
        params_monto_pendiente.extend(ars_ids)
    
    if medico_factura_ids:
        query_monto_pendiente += ' AND fd.medico_id IN (' + placeholders_medicos_f + ')'
        params_monto_pendiente.extend(medico_factura_ids)
    
    if medico_consulta_ids:
        query_monto_pendiente += ' AND fd.medico_consulta IN (' + placeholders_medicos_c + ')'
        params_monto_pendiente.extend(medico_consulta_ids)
    
    monto_pendiente = conn.execute(query_monto_pendiente, params_monto_pendiente).fetchone()['total']
    
    # Pacientes facturados (en el rango y filtros)
    query_facturados = '''
        SELECT COUNT(*) as total FROM facturas_detalle fd
        JOIN facturas f ON fd.factura_id = f.id
        WHERE fd.estado = 'facturado'
        AND f.fecha_factura BETWEEN %s AND %s
    '''
    params_facturados = [fecha_desde, fecha_hasta]
    
    if ars_ids:
        query_facturados += ' AND f.ars_id IN (' + placeholders_ars + ')'
        params_facturados.extend(ars_ids)
    
    if medico_consulta_ids:
        query_facturados += ' AND fd.medico_consulta IN (' + placeholders_medicos_c + ')'
        params_facturados.extend(medico_consulta_ids)
    elif medico_factura_ids:
        query_facturados += ' AND f.medico_id IN (' + placeholders_medicos_f + ')'
        params_facturados.extend(medico_factura_ids)
    
    pacientes_facturados = conn.execute(query_facturados, params_facturados).fetchone()['total']
    
    # ==================== FACTURACIÓN POR MES ====================
    if medico_consulta_ids:
        # Si filtramos por médicos consulta, sumar desde facturas_detalle
        query_mes = '''
            SELECT 
                DATE_FORMAT(f.fecha_factura, '%%Y-%%m') as mes,
                COALESCE(SUM(fd.monto), 0) as total_monto
            FROM facturas_detalle fd
            JOIN facturas f ON fd.factura_id = f.id
            WHERE fd.activo = 1 
            AND f.fecha_factura BETWEEN %s AND %s
            AND fd.medico_consulta IN (''' + ','.join(['%s'] * len(medico_consulta_ids)) + ''')
        '''
        params_mes = [fecha_desde, fecha_hasta] + medico_consulta_ids
        
        if ars_ids:
            query_mes += ' AND f.ars_id IN (' + placeholders_ars + ')'
            params_mes.extend(ars_ids)
        
        query_mes += ' GROUP BY DATE_FORMAT(f.fecha_factura, \'%%Y-%%m\') ORDER BY mes ASC'
    else:
        # Si no hay filtro de médico consulta, usar facturas normal
        query_mes = '''
            SELECT 
                DATE_FORMAT(fecha_factura, '%%Y-%%m') as mes,
                COALESCE(SUM(total), 0) as total_monto
            FROM facturas
            WHERE activo = 1 
            AND fecha_factura BETWEEN %s AND %s
        '''
        params_mes = [fecha_desde, fecha_hasta]
        
        if ars_ids:
            query_mes += ' AND ars_id IN (' + placeholders_ars + ')'
            params_mes.extend(ars_ids)
        
        if medico_factura_ids:
            query_mes += ' AND medico_id IN (' + placeholders_medicos_f + ')'
            params_mes.extend(medico_factura_ids)
        
        query_mes += ' GROUP BY DATE_FORMAT(fecha_factura, \'%%Y-%%m\') ORDER BY mes ASC'
    
    facturacion_por_mes = conn.execute(query_mes, params_mes).fetchall()
    
    # ==================== FACTURACIÓN POR ARS ====================
    if medico_consulta_ids:
        # Si filtramos por médicos consulta, sumar desde facturas_detalle
        query_ars = '''
            SELECT a.nombre_ars, COALESCE(SUM(fd.monto), 0) as total_monto
            FROM facturas_detalle fd
            JOIN facturas f ON fd.factura_id = f.id
            JOIN ars a ON f.ars_id = a.id
            WHERE fd.activo = 1
            AND f.fecha_factura BETWEEN %s AND %s
            AND fd.medico_consulta IN (''' + ','.join(['%s'] * len(medico_consulta_ids)) + ''')
        '''
        params_ars = [fecha_desde, fecha_hasta] + medico_consulta_ids
        
        if ars_ids:
            query_ars += ' AND f.ars_id IN (' + placeholders_ars + ')'
            params_ars.extend(ars_ids)
        
        query_ars += ' GROUP BY a.id, a.nombre_ars ORDER BY total_monto DESC'
    else:
        # Si no hay filtro de médico consulta, usar facturas normal
        query_ars = '''
            SELECT a.nombre_ars, COALESCE(SUM(f.total), 0) as total_monto
            FROM facturas f
            JOIN ars a ON f.ars_id = a.id
            WHERE f.activo = 1
            AND f.fecha_factura BETWEEN %s AND %s
        '''
        params_ars = [fecha_desde, fecha_hasta]
        
        if ars_ids:
            query_ars += ' AND f.ars_id IN (' + placeholders_ars + ')'
            params_ars.extend(ars_ids)
        
        if medico_factura_ids:
            query_ars += ' AND f.medico_id IN (' + placeholders_medicos_f + ')'
            params_ars.extend(medico_factura_ids)
        
        query_ars += ' GROUP BY a.id, a.nombre_ars ORDER BY total_monto DESC'
    
    facturacion_por_ars = conn.execute(query_ars, params_ars).fetchall()
    
    # ==================== FACTURACIÓN POR ARS Y MES (para gráfico) ====================
    if medico_consulta_ids:
        # Si filtramos por médicos consulta, sumar desde facturas_detalle
        query_ars_mes = '''
            SELECT 
                a.nombre_ars,
                DATE_FORMAT(f.fecha_factura, '%%Y-%%m') as mes,
                COALESCE(SUM(fd.monto), 0) as total_monto
            FROM facturas_detalle fd
            JOIN facturas f ON fd.factura_id = f.id
            JOIN ars a ON f.ars_id = a.id
            WHERE fd.activo = 1
            AND f.fecha_factura BETWEEN %s AND %s
            AND fd.medico_consulta IN (''' + ','.join(['%s'] * len(medico_consulta_ids)) + ''')
        '''
        params_ars_mes = [fecha_desde, fecha_hasta] + medico_consulta_ids
        
        if ars_ids:
            query_ars_mes += ' AND f.ars_id IN (' + placeholders_ars + ')'
            params_ars_mes.extend(ars_ids)
        
        query_ars_mes += ' GROUP BY a.id, a.nombre_ars, DATE_FORMAT(f.fecha_factura, \'%%Y-%%m\') ORDER BY a.nombre_ars, mes ASC'
    else:
        # Si no hay filtro de médico consulta, usar facturas normal
        query_ars_mes = '''
            SELECT 
                a.nombre_ars,
                DATE_FORMAT(f.fecha_factura, '%%Y-%%m') as mes,
                COALESCE(SUM(f.total), 0) as total_monto
            FROM facturas f
            JOIN ars a ON f.ars_id = a.id
            WHERE f.activo = 1
            AND f.fecha_factura BETWEEN %s AND %s
        '''
        params_ars_mes = [fecha_desde, fecha_hasta]
        
        if ars_ids:
            query_ars_mes += ' AND f.ars_id IN (' + placeholders_ars + ')'
            params_ars_mes.extend(ars_ids)
        
        if medico_factura_ids:
            query_ars_mes += ' AND f.medico_id IN (' + placeholders_medicos_f + ')'
            params_ars_mes.extend(medico_factura_ids)
        
        query_ars_mes += ' GROUP BY a.id, a.nombre_ars, DATE_FORMAT(f.fecha_factura, \'%%Y-%%m\') ORDER BY a.nombre_ars, mes ASC'
    
    facturacion_ars_mes = conn.execute(query_ars_mes, params_ars_mes).fetchall()

    # ==================== FACTURACIÓN POR MÉDICO PACIENTE Y MES (para gráfico) ====================
    # Siempre se calcula desde facturas_detalle porque el "médico paciente" viene de fd.medico_consulta
    query_medico_mes = '''
        SELECT
            COALESCE(m.nombre, 'Sin médico asignado') as medico_nombre,
            DATE_FORMAT(f.fecha_factura, '%%Y-%%m') as mes,
            COALESCE(SUM(fd.monto), 0) as total_monto
        FROM facturas_detalle fd
        JOIN facturas f ON fd.factura_id = f.id
        LEFT JOIN medicos m ON fd.medico_consulta = m.id
        WHERE fd.activo = 1
        AND f.activo = 1
        AND fd.estado = 'facturado'
        AND f.fecha_factura BETWEEN %s AND %s
    '''
    params_medico_mes = [fecha_desde, fecha_hasta]

    if ars_ids:
        query_medico_mes += ' AND f.ars_id IN (' + placeholders_ars + ')'
        params_medico_mes.extend(ars_ids)

    # Si viene filtro por médico consulta, aplicarlo
    if medico_consulta_ids:
        query_medico_mes += ' AND fd.medico_consulta IN (' + placeholders_medicos_c + ')'
        params_medico_mes.extend(medico_consulta_ids)

    # Si viene filtro por médico que factura, aplicarlo también
    if medico_factura_ids:
        query_medico_mes += ' AND f.medico_id IN (' + placeholders_medicos_f + ')'
        params_medico_mes.extend(medico_factura_ids)

    query_medico_mes += " GROUP BY medico_nombre, DATE_FORMAT(f.fecha_factura, '%%Y-%%m') ORDER BY medico_nombre, mes ASC"
    facturacion_medico_paciente_mes = conn.execute(query_medico_mes, params_medico_mes).fetchall()

    # ==================== FACTURACIÓN POR ARS + MÉDICO PACIENTE + MES (para gráfico de barras apiladas) ====================
    query_ars_medico_mes = '''
        SELECT
            a.nombre_ars,
            COALESCE(m.nombre, 'Sin médico asignado') as medico_nombre,
            DATE_FORMAT(f.fecha_factura, '%%Y-%%m') as mes,
            COALESCE(SUM(fd.monto), 0) as total_monto
        FROM facturas_detalle fd
        JOIN facturas f ON fd.factura_id = f.id
        JOIN ars a ON f.ars_id = a.id
        LEFT JOIN medicos m ON fd.medico_consulta = m.id
        WHERE fd.activo = 1
        AND f.activo = 1
        AND fd.estado = 'facturado'
        AND f.fecha_factura BETWEEN %s AND %s
    '''
    params_ars_medico_mes = [fecha_desde, fecha_hasta]

    if ars_ids:
        query_ars_medico_mes += ' AND f.ars_id IN (' + placeholders_ars + ')'
        params_ars_medico_mes.extend(ars_ids)

    if medico_consulta_ids:
        query_ars_medico_mes += ' AND fd.medico_consulta IN (' + placeholders_medicos_c + ')'
        params_ars_medico_mes.extend(medico_consulta_ids)

    if medico_factura_ids:
        query_ars_medico_mes += ' AND f.medico_id IN (' + placeholders_medicos_f + ')'
        params_ars_medico_mes.extend(medico_factura_ids)

    query_ars_medico_mes += " GROUP BY a.id, a.nombre_ars, medico_nombre, DATE_FORMAT(f.fecha_factura, '%%Y-%%m') ORDER BY mes ASC, a.nombre_ars ASC, medico_nombre ASC"
    facturacion_ars_medico_paciente_mes = conn.execute(query_ars_medico_mes, params_ars_medico_mes).fetchall()
    
    conn.close()
    
    return render_template('facturacion/dashboard.html',
                         total_facturas=total_facturas,
                         total_facturado=total_facturado,
                         ars_pendientes_detalle=ars_pendientes_detalle,
                         monto_pendiente=monto_pendiente,
                         pacientes_facturados=pacientes_facturados,
                         facturacion_por_mes=facturacion_por_mes,
                         facturacion_por_ars=facturacion_por_ars,
                         facturacion_ars_mes=facturacion_ars_mes,
                         facturacion_medico_paciente_mes=facturacion_medico_paciente_mes,
                         facturacion_ars_medico_paciente_mes=facturacion_ars_medico_paciente_mes,
                         fecha_desde=fecha_desde,
                         fecha_hasta=fecha_hasta,
                         ars_list=ars_list,
                         medicos_factura_list=medicos_factura_list,
                         medicos_consulta_list=medicos_consulta_list,
                         ars_ids_seleccionados=ars_ids,
                         medico_factura_ids_seleccionados=medico_factura_ids,
                         medico_consulta_ids_seleccionados=medico_consulta_ids,
                         es_administrador=es_administrador,
                         medico_usuario_id=medico_usuario_id)


@app.route('/facturacion/dashboard/detalle-mes')
@login_required
def facturacion_dashboard_detalle_mes():
    """Detalle de facturas que componen una barra del gráfico (por mes)."""
    # Perfiles permitidos (igual al dashboard)
    if current_user.perfil not in ['Administrador', 'Registro de Facturas', 'Nivel 2']:
        flash('No tienes permisos para acceder a esta sección', 'error')
        return redirect(url_for('facturacion_menu'))

    from datetime import datetime, date

    mes = (request.args.get('mes') or '').strip()  # formato esperado: YYYY-MM
    fecha_desde = (request.args.get('fecha_desde') or '').strip()
    fecha_hasta = (request.args.get('fecha_hasta') or '').strip()

    # Si viene "mes", calcular rango del mes (YYYY-MM-01 a YYYY-MM-último)
    if mes and (not fecha_desde or not fecha_hasta):
        try:
            y, m = mes.split('-')
            y_i = int(y)
            m_i = int(m)
            start = date(y_i, m_i, 1)
            # last day: first day next month minus 1 day
            if m_i == 12:
                end = date(y_i + 1, 1, 1)
            else:
                end = date(y_i, m_i + 1, 1)
            end = end.fromordinal(end.toordinal() - 1)
            fecha_desde = start.strftime('%Y-%m-%d')
            fecha_hasta = end.strftime('%Y-%m-%d')
        except Exception:
            pass

    # Filtros (mismos nombres que el dashboard)
    ars_ids = request.args.getlist('ars_id', type=int)
    medico_factura_ids = request.args.getlist('medico_factura_id', type=int)
    medico_consulta_ids = request.args.getlist('medico_consulta_id', type=int)
    ars_ids = [i for i in ars_ids if i]
    medico_factura_ids = [i for i in medico_factura_ids if i]
    medico_consulta_ids = [i for i in medico_consulta_ids if i]

    # Si medico_consulta_ids está presente, no es excluyente aquí; se aplica por EXISTS

    if not fecha_desde or not fecha_hasta:
        flash('Faltan parámetros de fecha para ver el detalle.', 'error')
        return redirect(url_for('facturacion_dashboard'))

    conn = get_db_connection()

    # placeholders para IN
    placeholders_ars = ','.join(['%s'] * len(ars_ids)) if ars_ids else ''
    placeholders_med_f = ','.join(['%s'] * len(medico_factura_ids)) if medico_factura_ids else ''
    placeholders_med_c = ','.join(['%s'] * len(medico_consulta_ids)) if medico_consulta_ids else ''

    query = '''
        SELECT DISTINCT
            f.id,
            f.fecha_factura,
            a.nombre_ars,
            COALESCE(f.ncf_numero, f.ncf) as ncf_numero,
            f.total
        FROM facturas f
        JOIN ars a ON f.ars_id = a.id
        WHERE f.activo = 1
          AND f.fecha_factura BETWEEN %s AND %s
    '''
    params = [fecha_desde, fecha_hasta]

    if ars_ids:
        query += ' AND f.ars_id IN (' + placeholders_ars + ')'
        params.extend(ars_ids)

    if medico_factura_ids:
        query += ' AND f.medico_id IN (' + placeholders_med_f + ')'
        params.extend(medico_factura_ids)

    if medico_consulta_ids:
        query += '''
          AND EXISTS (
              SELECT 1
              FROM facturas_detalle fd
              WHERE fd.factura_id = f.id
                AND fd.activo = 1
                AND fd.medico_consulta IN (''' + placeholders_med_c + ''')
          )
        '''
        params.extend(medico_consulta_ids)

    query += ' ORDER BY f.fecha_factura DESC, f.id DESC'

    facturas = conn.execute(query, params).fetchall()
    conn.close()

    # Formato para header
    mes_label = None
    try:
        if mes and len(mes) == 7 and '-' in mes:
            dt = datetime.strptime(mes + '-01', '%Y-%m-%d')
            mes_label = dt.strftime('%B %Y')  # locale puede variar; template lo muestra simple
    except Exception:
        mes_label = None

    return render_template(
        'facturacion/dashboard_detalle_mes.html',
        facturas=facturas,
        mes=mes,
        mes_label=mes_label,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta
    )

@app.route('/facturacion/ver-factura/<int:factura_id>')
@login_required
def facturacion_ver_factura(factura_id):
    """Ver factura completa generada (incluye anuladas)."""
    conn = get_db_connection()
    
    # Obtener datos de la factura (incluyendo email del médico)
    factura = conn.execute('''
        SELECT f.*, a.nombre_ars, a.rnc as ars_rnc, 
               m.nombre as medico_nombre, m.especialidad as medico_especialidad, 
               m.cedula as medico_cedula, m.exequatur as medico_exequatur,
               m.email as medico_email,
               n.tipo as ncf_tipo, n.prefijo as ncf_prefijo, n.fecha_fin as ncf_fecha_fin
        FROM facturas f
        JOIN ars a ON f.ars_id = a.id
        JOIN medicos m ON f.medico_id = m.id
        LEFT JOIN ncf n ON f.ncf_id = n.id
        WHERE f.id = %s
    ''', (factura_id,)).fetchone()
    
    if not factura:
        flash('Factura no encontrada', 'error')
        conn.close()
        return redirect(url_for('facturacion_historico'))
    
    # Obtener pacientes de la factura
    pacientes = conn.execute('''
        SELECT fd.*, m.nombre as medico_nombre
        FROM facturas_detalle fd
        JOIN medicos m ON fd.medico_id = m.id
        WHERE fd.factura_id = %s
        ORDER BY fd.id
    ''', (factura_id,)).fetchall()
    
    # Obtener centro médico por defecto del médico
    centro_medico = conn.execute('''
        SELECT c.nombre, c.direccion
        FROM medico_centro mc
        JOIN centros_medicos c ON mc.centro_id = c.id
        WHERE mc.medico_id = %s AND mc.es_defecto = 1 AND mc.activo = 1 AND c.activo = 1
        LIMIT 1
    ''', (factura['medico_id'],)).fetchone()
    
    # Si no hay centro por defecto, buscar el primero disponible
    if not centro_medico:
        centro_medico = conn.execute('''
            SELECT c.nombre, c.direccion
            FROM medico_centro mc
            JOIN centros_medicos c ON mc.centro_id = c.id
            WHERE mc.medico_id = %s AND mc.activo = 1 AND c.activo = 1
            LIMIT 1
        ''', (factura['medico_id'],)).fetchone()
    
    # Si aún no hay centro, usar valores por defecto
    if not centro_medico:
        centro_medico = {
            'nombre': 'Centro Oriental de Ginecología y Obstetricia',
            'direccion': 'Zona Oriental, República Dominicana'
        }

    ecf_envio = None
    ecf_motivos = []
    try:
        _ensure_facturacion_schema()
        ecf_envio = conn.execute(
            'SELECT * FROM ecf_envios WHERE factura_id = %s ORDER BY id DESC LIMIT 1',
            (factura_id,),
        ).fetchone()
        if ecf_envio:
            from dgii.ecf_builder import extract_motivos_respuesta
            raw = ecf_envio.get('respuesta_json')
            parsed = None
            if raw:
                try:
                    parsed = json.loads(raw) if isinstance(raw, str) else raw
                except Exception:
                    parsed = None
            ecf_motivos = extract_motivos_respuesta(parsed)
            est = (ecf_envio.get('estado') or '').lower()
            es_error = any(x in est for x in ('rechaz', 'error', 'rejected'))
            if not es_error:
                ecf_motivos = []
            elif not ecf_motivos and ecf_envio.get('error_text'):
                ecf_motivos = [ecf_envio['error_text']]
    except Exception:
        ecf_envio = None
        ecf_motivos = []

    puede_nota_credito = False
    try:
        puede_nota_credito, _nc_msg = _factura_puede_nota_credito(conn, factura_id)
    except Exception:
        puede_nota_credito = False
    
    conn.close()
    
    # Calcular totales (sin ITBIS)
    subtotal = factura['total']
    itbis = 0
    total_final = subtotal
    
    from dgii.qr import timbre_from_envio
    ecf_timbre = timbre_from_envio(dict(ecf_envio) if ecf_envio else None)

    return render_template('facturacion/ver_factura.html',
                         factura=factura,
                         pacientes=pacientes,
                         subtotal=subtotal,
                         itbis=itbis,
                         total=total_final,
                         centro_medico=centro_medico,
                         ecf_envio=ecf_envio,
                         ecf_motivos=ecf_motivos,
                         ecf_timbre=ecf_timbre,
                         puede_nota_credito=puede_nota_credito)

@app.route('/facturacion/enviar-email/<int:factura_id>', methods=['POST'])
@login_required
def facturacion_enviar_email(factura_id):
    """Enviar factura por email con PDF adjunto"""
    conn = get_db_connection()
    
    try:
        # Obtener destinatario del formulario
        destinatario = request.form.get('destinatario', '').strip()
        
        if not destinatario:
            flash('Debes proporcionar un email de destinatario', 'error')
            return redirect(url_for('facturacion_ver_factura', factura_id=factura_id))
        
        # Obtener datos de la factura
        factura = conn.execute('''
            SELECT f.*, a.nombre_ars, a.rnc as ars_rnc, 
                   m.nombre as medico_nombre, m.especialidad as medico_especialidad, 
                   m.cedula as medico_cedula, m.exequatur as medico_exequatur,
                   m.email as medico_email,
                   n.tipo as ncf_tipo, n.prefijo as ncf_prefijo, n.fecha_fin as ncf_fecha_fin
            FROM facturas f
            JOIN ars a ON f.ars_id = a.id
            JOIN medicos m ON f.medico_id = m.id
            LEFT JOIN ncf n ON f.ncf_id = n.id
            WHERE f.id = %s AND f.activo = 1
        ''', (factura_id,)).fetchone()
        
        if not factura:
            flash('Factura no encontrada', 'error')
            conn.close()
            return redirect(url_for('facturacion_historico'))
        
        # Obtener pacientes de la factura
        pacientes = conn.execute('''
            SELECT fd.*, m.nombre as medico_nombre, m.especialidad as medico_especialidad,
                   m.cedula as medico_cedula, m.exequatur as medico_exequatur,
                   a.nombre_ars, a.rnc as ars_rnc, ca.codigo_ars
            FROM facturas_detalle fd
            JOIN medicos m ON fd.medico_id = m.id
            JOIN ars a ON fd.ars_id = a.id
            LEFT JOIN codigo_ars ca ON ca.medico_id = m.id AND ca.ars_id = a.id
            WHERE fd.factura_id = %s
            ORDER BY fd.id
        ''', (factura_id,)).fetchall()
        
        if not pacientes:
            flash('No se encontraron pacientes en esta factura', 'error')
            conn.close()
            return redirect(url_for('facturacion_ver_factura', factura_id=factura_id))
        
        # Generar PDF
        if REPORTLAB_AVAILABLE:
            # Obtener datos del NCF
            ncf_data = conn.execute('SELECT fecha_fin, tipo FROM ncf WHERE id = %s', (factura['ncf_id'],)).fetchone()
            
            # Generar PDF
            ncf_numero = factura['ncf_numero'] if factura['ncf_numero'] else factura.get('ncf', 'N/A')
            pdf_buffer = generar_pdf_factura(factura_id, ncf_numero, factura['fecha_factura'], pacientes, factura['total'], ncf_data)
            
            # Enviar email de manera asíncrona (no bloquea la respuesta)
            # Crear copia del buffer para el thread
            email_pdf_buffer = BytesIO(pdf_buffer.getvalue())
            
            def enviar_email_async():
                if enviar_email_factura(destinatario, factura_id, ncf_numero, email_pdf_buffer, factura['total']):
                    print(f'✅ Factura enviada exitosamente a {destinatario}')
                else:
                    print('⚠️ Hubo un problema al enviar el email')
            
            threading.Thread(target=enviar_email_async).start()
            flash(f'✅ Factura enviándose a {destinatario}. Recibirás el email en breve.', 'success')
        else:
            flash('No se puede generar el PDF. ReportLab no está disponible.', 'error')
        
        conn.close()
        return redirect(url_for('facturacion_ver_factura', factura_id=factura_id))
        
    except Exception as e:
        print(f"❌ Error al enviar email de factura: {e}")
        if conn:
            conn.close()
        flash(f'Error al enviar la factura por email: {str(e)}', 'error')
        return redirect(url_for('facturacion_ver_factura', factura_id=factura_id))

@app.route('/facturacion/descargar-pdf/<int:factura_id>')
@login_required
def facturacion_descargar_pdf(factura_id):
    """Descargar PDF de factura generada"""
    conn = get_db_connection()
    
    try:
        # Obtener datos de la factura
        factura = conn.execute('''
            SELECT f.*, a.nombre_ars, a.rnc as ars_rnc, 
                   m.nombre as medico_nombre, m.especialidad as medico_especialidad, 
                   m.cedula as medico_cedula, m.exequatur as medico_exequatur,
                   m.email as medico_email,
                   n.tipo as ncf_tipo, n.prefijo as ncf_prefijo, n.fecha_fin as ncf_fecha_fin
            FROM facturas f
            JOIN ars a ON f.ars_id = a.id
            JOIN medicos m ON f.medico_id = m.id
            LEFT JOIN ncf n ON f.ncf_id = n.id
            WHERE f.id = %s AND f.activo = 1
        ''', (factura_id,)).fetchone()
        
        if not factura:
            flash('Factura no encontrada', 'error')
            conn.close()
            return redirect(url_for('facturacion_historico'))
        
        # Obtener pacientes de la factura
        pacientes = conn.execute('''
            SELECT fd.*, m.nombre as medico_nombre, m.especialidad as medico_especialidad,
                   m.cedula as medico_cedula, m.exequatur as medico_exequatur,
                   a.nombre_ars, a.rnc as ars_rnc, ca.codigo_ars
            FROM facturas_detalle fd
            JOIN medicos m ON fd.medico_id = m.id
            JOIN ars a ON fd.ars_id = a.id
            LEFT JOIN codigo_ars ca ON ca.medico_id = m.id AND ca.ars_id = a.id
            WHERE fd.factura_id = %s
            ORDER BY fd.id
        ''', (factura_id,)).fetchall()
        
        if not pacientes:
            flash('No se encontraron pacientes en esta factura', 'error')
            conn.close()
            return redirect(url_for('facturacion_ver_factura', factura_id=factura_id))
        
        # Generar PDF
        if REPORTLAB_AVAILABLE:
            # Obtener datos del NCF
            ncf_data = conn.execute('SELECT fecha_fin, tipo FROM ncf WHERE id = %s', (factura['ncf_id'],)).fetchone()
            
            # Generar PDF
            ncf_numero = factura['ncf_numero'] if factura['ncf_numero'] else factura.get('ncf', 'N/A')
            pdf_buffer = generar_pdf_factura(factura_id, ncf_numero, factura['fecha_factura'], pacientes, factura['total'], ncf_data)
            
            conn.close()
            
            # Nombre del archivo
            nombre_archivo = f"Factura_{factura_id}_NCF_{ncf_numero.replace(' ', '_')}.pdf"
            
            return send_file(
                pdf_buffer,
                mimetype='application/pdf',
                as_attachment=True,
                download_name=nombre_archivo
            )
        else:
            flash('No se puede generar el PDF. ReportLab no está disponible.', 'error')
            conn.close()
            return redirect(url_for('facturacion_ver_factura', factura_id=factura_id))
        
    except Exception as e:
        print(f"❌ Error al descargar PDF de factura: {e}")
        if conn:
            conn.close()
        flash(f'Error al descargar el PDF: {str(e)}', 'error')
        return redirect(url_for('facturacion_ver_factura', factura_id=factura_id))


@app.route('/facturacion/ecf-qr/<int:factura_id>.png')
@login_required
def facturacion_ecf_qr(factura_id):
    """PNG del QR de consulta timbre DGII (RI e-CF)."""
    conn = get_db_connection()
    try:
        timbre = _ecf_timbre_for_factura(conn, factura_id)
    finally:
        conn.close()
    if not timbre:
        return ('', 404)
    from dgii.qr import qr_png_bytes
    png = qr_png_bytes(timbre['url'], scale=5)
    return send_file(BytesIO(png), mimetype='image/png')


@app.route('/facturacion/descargar-excel/<int:factura_id>')
@login_required
def facturacion_descargar_excel(factura_id):
    """Descargar Excel de factura generada"""
    conn = get_db_connection()
    
    try:
        # Obtener datos de la factura
        factura = conn.execute('''
            SELECT f.*, a.nombre_ars, a.rnc as ars_rnc, 
                   m.nombre as medico_nombre, m.especialidad as medico_especialidad, 
                   m.cedula as medico_cedula, m.exequatur as medico_exequatur,
                   m.email as medico_email,
                   n.tipo as ncf_tipo, n.prefijo as ncf_prefijo, n.fecha_fin as ncf_fecha_fin
            FROM facturas f
            JOIN ars a ON f.ars_id = a.id
            JOIN medicos m ON f.medico_id = m.id
            LEFT JOIN ncf n ON f.ncf_id = n.id
            WHERE f.id = %s AND f.activo = 1
        ''', (factura_id,)).fetchone()
        
        if not factura:
            flash('Factura no encontrada', 'error')
            conn.close()
            return redirect(url_for('facturacion_historico'))
        
        # Obtener pacientes de la factura
        pacientes = conn.execute('''
            SELECT fd.*, m.nombre as medico_nombre, m.especialidad as medico_especialidad,
                   m.cedula as medico_cedula, m.exequatur as medico_exequatur,
                   a.nombre_ars, a.rnc as ars_rnc, ca.codigo_ars
            FROM facturas_detalle fd
            JOIN medicos m ON fd.medico_id = m.id
            JOIN ars a ON fd.ars_id = a.id
            LEFT JOIN codigo_ars ca ON ca.medico_id = m.id AND ca.ars_id = a.id
            WHERE fd.factura_id = %s
            ORDER BY fd.id
        ''', (factura_id,)).fetchall()
        
        if not pacientes:
            flash('No se encontraron pacientes en esta factura', 'error')
            conn.close()
            return redirect(url_for('facturacion_ver_factura', factura_id=factura_id))
        
        # Obtener datos del NCF
        ncf_data = conn.execute('SELECT fecha_fin, tipo FROM ncf WHERE id = %s', (factura['ncf_id'],)).fetchone()
        
        # Obtener centro médico (con manejo de error si no existe centro_medico_id)
        centro_medico = None
        if 'centro_medico_id' in factura.keys() and factura['centro_medico_id']:
            centro_medico = conn.execute('SELECT * FROM centros_medicos WHERE id = %s', (factura['centro_medico_id'],)).fetchone()
        
        # Si no hay centro médico, obtener el predeterminado
        if not centro_medico:
            centro_medico = conn.execute('SELECT * FROM centros_medicos WHERE id = 1').fetchone()
        
        # Generar Excel
        ncf_numero = factura['ncf_numero'] if factura['ncf_numero'] else factura.get('ncf', 'N/A')
        excel_buffer = generar_excel_factura(factura_id, ncf_numero, factura['fecha_factura'], pacientes, factura['total'], ncf_data, centro_medico, factura)
        
        conn.close()
        
        # Nombre del archivo
        nombre_archivo = f"Factura_{factura_id}_NCF_{ncf_numero.replace(' ', '_')}.xlsx"
        
        return send_file(
            excel_buffer,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            as_attachment=True,
            download_name=nombre_archivo
        )
        
    except Exception as e:
        print(f"❌ Error al descargar Excel de factura: {e}")
        import traceback
        traceback.print_exc()
        if conn:
            conn.close()
        flash(f'Error al descargar el Excel: {str(e)}', 'error')
        return redirect(url_for('facturacion_ver_factura', factura_id=factura_id))

@app.route('/facturacion/paciente/<int:paciente_id>/editar', methods=['GET', 'POST'])
@login_required
def facturacion_paciente_editar(paciente_id):
    """Editar un paciente pendiente de facturación"""
    conn = get_db_connection()
    
    # Detectar si viene de facturación (doble click)
    from_factura = request.args.get('from_factura') == '1' or request.form.get('from_factura') == '1'
    ars_id_return = request.args.get('ars_id') or request.form.get('ars_id')
    ncf_id_return = request.args.get('ncf_id') or request.form.get('ncf_id')
    medico_id_return = request.args.get('medico_id') or request.form.get('medico_id')
    fecha_return = request.args.get('fecha') or request.form.get('fecha')
    
    # Verificar que el paciente existe y está pendiente
    paciente = conn.execute('''
        SELECT * FROM facturas_detalle WHERE id = %s
    ''', (paciente_id,)).fetchone()
    
    if not paciente:
        flash('Paciente no encontrado', 'error')
        return redirect(url_for('facturacion_pacientes_pendientes'))
    
    if paciente['estado'] != 'pendiente':
        flash('No se puede editar un registro facturado', 'error')
        return redirect(url_for('facturacion_pacientes_pendientes'))
    
    if request.method == 'POST':
        try:
            # Obtener datos del formulario
            nss_raw = request.form.get('nss', '')
            nombre_raw = request.form.get('nombre', '')
            fecha = request.form.get('fecha', '').strip()
            autorizacion_raw = request.form.get('autorizacion', '')
            servicio_raw = request.form.get('servicio', '')
            monto = request.form.get('monto', type=float, default=0)

            # Validar caracteres (integridad)
            try:
                nss = _validate_or_raise(nss_raw, _RE_NSS, 'NSS', max_len=20)
                nombre = _validate_or_raise(nombre_raw, _RE_NOMBRE, 'Nombre del paciente', max_len=200)
                servicio = _validate_or_raise(servicio_raw, _RE_TEXTO_GENERAL, 'Servicio', max_len=200)
                autorizacion = _validate_or_raise(autorizacion_raw, _RE_AUTORIZACION, 'Autorización', max_len=50)
            except ValueError as ve:
                flash(f'❌ {str(ve)}', 'error')
                conn.close()
                return redirect(url_for('facturacion_paciente_editar', paciente_id=paciente_id))
            
            # Validaciones
            if not nss or not nombre:
                flash('NSS y Nombre son obligatorios', 'error')
                conn.close()
                return redirect(url_for('facturacion_paciente_editar', paciente_id=paciente_id))
            
            # Validar que la fecha no sea futura
            try:
                from datetime import date
                fecha_obj = date.fromisoformat(fecha) if isinstance(fecha, str) else fecha
                fecha_hoy_rd = obtener_fecha_rd()
                if fecha_obj > fecha_hoy_rd:
                    flash('❌ La fecha de consulta no puede ser futura', 'error')
                    conn.close()
                    return redirect(url_for('facturacion_paciente_editar', paciente_id=paciente_id))
            except:
                pass  # Si hay error en el formato, dejar que continúe (se validará después)
            
            # Verificar autorización única (excepto el mismo registro)
            existe_autorizacion = conn.execute('''
                SELECT id FROM facturas_detalle 
                WHERE autorizacion = %s AND id != %s
            ''', (autorizacion, paciente_id)).fetchone()
            
            if existe_autorizacion:
                flash('Esta autorización ya existe en otro registro', 'error')
                conn.close()
                return redirect(url_for('facturacion_paciente_editar', paciente_id=paciente_id))
            
            # Actualizar registro
            conn.execute('''
                UPDATE facturas_detalle
                SET nss = %s, nombre_paciente = %s, fecha_servicio = %s,
                    autorizacion = %s, descripcion_servicio = %s, monto = %s
                WHERE id = %s
            ''', (nss, nombre, fecha, autorizacion, servicio, monto, paciente_id))
            
            conn.commit()
            conn.close()
            
            flash('✅ Registro actualizado exitosamente', 'success')
            
            # Si viene de facturación, volver ahí con formulario auto-submit
            if from_factura and ars_id_return and ncf_id_return and medico_id_return and fecha_return:
                # Renderizar página intermedia que hace POST automático
                return render_template('facturacion/volver_facturacion.html',
                                     ars_id=ars_id_return,
                                     ncf_id=ncf_id_return,
                                     medico_id=medico_id_return,
                                     fecha=fecha_return)
            
            return redirect(url_for('facturacion_pacientes_pendientes'))
            
        except Exception as e:
            conn.close()
            flash(f'Error al actualizar: {str(e)}', 'error')
            return redirect(url_for('facturacion_paciente_editar', paciente_id=paciente_id))
    
    # GET: Mostrar formulario de edición
    # Obtener listas para los selects
    medicos = conn.execute('SELECT * FROM medicos WHERE activo = 1 ORDER BY nombre').fetchall()
    ars_list = conn.execute('SELECT * FROM ars WHERE activo = 1 ORDER BY nombre_ars').fetchall()
    conn.close()
    
    # Fecha actual para validación (no permitir fechas futuras) - Zona horaria RD
    fecha_actual = obtener_fecha_rd().strftime('%Y-%m-%d')

    # Normalizar fecha_servicio para input type="date" (debe ser YYYY-MM-DD)
    fecha_servicio_iso = ''
    try:
        from datetime import datetime
        fs = paciente.get('fecha_servicio')
        if fs:
            if hasattr(fs, 'strftime'):
                fecha_servicio_iso = fs.strftime('%Y-%m-%d')
            elif isinstance(fs, str):
                fs = fs.strip()
                for fmt in ['%Y-%m-%d', '%Y-%m-%d %H:%M:%S', '%d/%m/%Y']:
                    try:
                        fecha_servicio_iso = datetime.strptime(fs, fmt).strftime('%Y-%m-%d')
                        break
                    except Exception:
                        continue
                if not fecha_servicio_iso and len(fs) >= 10:
                    # Último intento: tomar primeros 10 chars si parece ISO
                    candidato = fs[:10]
                    if candidato.count('-') == 2:
                        fecha_servicio_iso = candidato
    except Exception:
        fecha_servicio_iso = ''
    
    return render_template('facturacion/paciente_editar.html', 
                         paciente=paciente,
                         medicos=medicos,
                         ars_list=ars_list,
                         from_factura=from_factura,
                         ars_id_return=ars_id_return,
                         ncf_id_return=ncf_id_return,
                         medico_id_return=medico_id_return,
                         fecha_return=fecha_return,
                         fecha_actual=fecha_actual,
                         fecha_servicio_iso=fecha_servicio_iso)

@app.route('/facturacion/paciente/<int:paciente_id>/eliminar')
@login_required
def facturacion_paciente_eliminar(paciente_id):
    """Eliminar (DELETE real) un paciente pendiente de facturación"""
    conn = get_db_connection()
    
    # Verificar que el paciente existe
    paciente = conn.execute('''
        SELECT * FROM facturas_detalle WHERE id = %s
    ''', (paciente_id,)).fetchone()
    
    if not paciente:
        flash('❌ Paciente no encontrado', 'error')
        conn.close()
        return redirect(url_for('facturacion_pacientes_pendientes'))
    
    # Verificar que NO esté facturado (no tiene factura_id)
    if paciente['factura_id'] is not None:
        flash('❌ No se puede eliminar un registro que ya está en una factura', 'error')
        conn.close()
        return redirect(url_for('facturacion_pacientes_pendientes'))
    
    # Verificar que esté pendiente
    if paciente['estado'] != 'pendiente':
        flash('❌ Solo se pueden eliminar registros pendientes', 'error')
        conn.close()
        return redirect(url_for('facturacion_pacientes_pendientes'))
    
    try:
        # ELIMINACIÓN FÍSICA (DELETE real)
        conn.execute('''
            DELETE FROM facturas_detalle WHERE id = %s
        ''', (paciente_id,))
        
        conn.commit()
        conn.close()
        
        flash('✅ Registro eliminado exitosamente', 'success')
    except Exception as e:
        conn.close()
        flash(f'❌ Error al eliminar: {str(e)}', 'error')
    
    return redirect(url_for('facturacion_pacientes_pendientes'))

# ========== APIs PARA AUTOCOMPLETAR ==========
@app.route('/api/facturacion/buscar-paciente/<nss>')
@app.route('/api/facturacion/buscar-paciente/<nss>/<int:ars_id>')
def api_buscar_paciente(nss, ars_id=None):
    """API para buscar paciente por NSS + ARS (llave única)"""
    conn = get_db_connection()
    
    # Si se proporciona ARS, buscar por NSS + ARS (llave única)
    if ars_id:
        paciente = conn.execute('''
            SELECT p.*, a.nombre_ars 
            FROM pacientes p
            LEFT JOIN ars a ON p.ars_id = a.id
            WHERE p.nss = %s AND p.ars_id = %s AND p.activo = 1
        ''', (nss, ars_id)).fetchone()
    else:
        # Si no se proporciona ARS, buscar solo por NSS (puede haber múltiples)
        paciente = conn.execute('''
            SELECT p.*, a.nombre_ars 
            FROM pacientes p
            LEFT JOIN ars a ON p.ars_id = a.id
            WHERE p.nss = %s AND p.activo = 1
            LIMIT 1
        ''', (nss,)).fetchone()
    
    conn.close()
    
    if paciente:
        return jsonify({
            'encontrado': True,
            'nombre': paciente['nombre'],
            'ars_id': paciente['ars_id'],
            'ars_nombre': paciente['nombre_ars'] if paciente['nombre_ars'] else ''
        })
    else:
        return jsonify({'encontrado': False})

@app.route('/api/facturacion/buscar-servicio')
def api_buscar_servicio():
    """API para buscar servicios (autocompletado)"""
    query = request.args.get('q', '')
    conn = get_db_connection()
    servicios = conn.execute('''
        SELECT id, descripcion, precio_base 
        FROM tipos_servicios 
        WHERE descripcion LIKE %s AND activo = 1 
        ORDER BY descripcion 
        LIMIT 10
    ''', (f'%{query}%',)).fetchall()
    conn.close()
    
    return jsonify([{
        'id': s['id'],
        'descripcion': s['descripcion'],
        'precio_base': s['precio_base']
    } for s in servicios])

# ==================== SEO ROUTES ====================
@app.route('/sitemap.xml')
def sitemap():
    """Genera sitemap.xml dinámico para SEO"""
    from flask import make_response
    
    # Páginas principales (optimizadas para SEO)
    base_url = _canonical_base_url()
    urls = [
        {'path': url_for('index'), 'priority': '1.0', 'changefreq': 'daily'},
        {'path': url_for('services'), 'priority': '0.9', 'changefreq': 'weekly'},
        {'path': url_for('aesthetic_treatments'), 'priority': '0.95', 'changefreq': 'weekly'},
        {'path': url_for('about'), 'priority': '0.85', 'changefreq': 'monthly'},
        {'path': url_for('testimonials'), 'priority': '0.8', 'changefreq': 'weekly'},
        {'path': url_for('contact'), 'priority': '0.9', 'changefreq': 'monthly'},
        {'path': url_for('request_appointment'), 'priority': '1.0', 'changefreq': 'daily'},
        {'path': url_for('seo_ginecologa_santo_domingo'), 'priority': '0.85', 'changefreq': 'weekly'},
        {'path': url_for('seo_control_embarazo'), 'priority': '0.9', 'changefreq': 'weekly'},
        {'path': url_for('seo_chequeo_ginecologico'), 'priority': '0.9', 'changefreq': 'weekly'},
        {'path': url_for('seo_ginecologa_ars'), 'priority': '0.9', 'changefreq': 'monthly'},
        {'path': url_for('seo_primera_consulta'), 'priority': '0.8', 'changefreq': 'monthly'},
        {'path': url_for('seo_jinekolojis_santo_domingo'), 'priority': '0.85', 'changefreq': 'weekly'},
        {'path': url_for('pagar_consulta'), 'priority': '0.6', 'changefreq': 'monthly'},
        {'path': url_for('pagar_consulta_ht'), 'priority': '0.6', 'changefreq': 'monthly'},
    ]
    # Versiones en inglés y kreyòl (solo las páginas ya traducidas; las demás llevan noindex)
    for endpoint in sorted(i18n_sitio.PAGINAS_TRADUCIDAS):
        if endpoint == 'cobro_pagar' or endpoint in _PAR_ESPANOL:
            continue                      # enlace privado de cobro / página que ya es la versión kreyòl
        ruta = url_for(endpoint)
        for idioma in i18n_sitio.PREFIJOS:
            if idioma == 'ht' and endpoint in _PAR_KREYOL:
                continue                  # su versión kreyòl ya está en la lista (/peye-konsiltasyon)
            urls.append({'path': '/' + idioma + ruta, 'priority': '0.7', 'changefreq': 'monthly',
                         'exacta': True})
    try:
        publicados = _articulos_publicados()
    except Exception as e:
        print(f"⚠️ sitemap: no se pudieron leer los artículos: {e}")
        publicados = []
    if publicados:
        # lastmod de /articulos = fecha del artículo más reciente: así Google ve que la lista cambió
        fechas = [f for f in ((a.get('updated_at') or a.get('published_at')) for a in publicados) if f]
        urls.append({'path': url_for('articulos_lista'), 'priority': '0.8', 'changefreq': 'weekly',
                     'lastmod': max(fechas).strftime('%Y-%m-%d') if fechas else None})
        for art in publicados:
            mod = art.get('updated_at') or art.get('published_at')
            urls.append({'path': url_for('articulo_detalle', slug=art['slug']), 'priority': '0.7',
                         'changefreq': 'monthly', 'lastmod': mod.strftime('%Y-%m-%d') if mod else None})

    # XML válido (esto impacta directamente a Google Search Console)
    sitemap_xml = '<?xml version="1.0" encoding="UTF-8"?>\n'
    sitemap_xml += '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
    sitemap_xml += 'xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">\n'
    og_image = f"{base_url}{_canonicalize_path(url_for('static', filename='images/dra-shirley-share.jpg'))}?v=10"
    
    for url in urls:
        ruta = url.get('path', '/')
        loc = f"{base_url}{ruta if url.get('exacta') else _canonicalize_path(ruta)}"
        sitemap_xml += '  <url>\n'
        sitemap_xml += f'    <loc>{loc}</loc>\n'
        if url.get('lastmod'):
            sitemap_xml += f'    <lastmod>{url["lastmod"]}</lastmod>\n'
        sitemap_xml += f'    <changefreq>{url["changefreq"]}</changefreq>\n'
        sitemap_xml += f'    <priority>{url["priority"]}</priority>\n'
        sitemap_xml += '    <image:image>\n'
        sitemap_xml += f'      <image:loc>{og_image}</image:loc>\n'
        sitemap_xml += '    </image:image>\n'
        sitemap_xml += '  </url>\n'
    
    sitemap_xml += '</urlset>\n'
    
    response = make_response(sitemap_xml)
    response.headers['Content-Type'] = 'application/xml; charset=utf-8'
    response.headers['Cache-Control'] = 'public, max-age=3600'
    return response

@app.route('/robots.txt')
def robots_txt():
    """Archivo robots.txt dinámico para control de crawlers"""
    base_url = _canonical_base_url()
    
    # IMPORTANTE: NO bloquear /static/ porque ahí vive /static/sitemap.xml y otros recursos que Google necesita leer.
    content = f"""User-agent: *
Allow: /

# Permitir acceso a recursos estáticos
Allow: /static/
Allow: /images/
Allow: /css/
Allow: /js/
Allow: /llms.txt

# Bloquear acceso a secciones privadas
Disallow: /admin/
Disallow: /login
Disallow: /cambiar-password-obligatorio
Disallow: /solicitar-recuperacion
Disallow: /recuperar-contrasena/
Disallow: /facturacion/

# Bloquear acceso a archivos sensibles
Disallow: /*.env
Disallow: /*.log
Disallow: /database.db
Disallow: /requirements.txt
Disallow: /Procfile

# Sitemap
Sitemap: {base_url}/sitemap.xml
"""
    response = make_response(content)
    response.headers["Content-Type"] = "text/plain"
    response.headers['Cache-Control'] = 'public, max-age=3600'
    return response


@app.route('/llms.txt')
def llms_txt():
    """Resumen del consultorio para crawlers / asistentes de IA."""
    path = os.path.join(app.root_path, 'static', 'llms.txt')
    try:
        with open(path, 'r', encoding='utf-8') as f:
            content = f.read()
    except OSError:
        content = (
            "# Dra. Shirley Ramírez\n"
            f"# {_canonical_base_url()}\n"
            "Ginecóloga y obstetra en Santo Domingo Este. WhatsApp: +1 829-740-5073\n"
        )
    response = make_response(content)
    response.headers['Content-Type'] = 'text/plain; charset=utf-8'
    response.headers['Cache-Control'] = 'public, max-age=3600'
    return response

# ====================
# Compatibilidad SEO / cachés antiguos
# - Algunos bots y Google piden /favicon.ico en la raíz
# - /favicon.ico debe existir aunque haya <link rel="icon"> en HTML
# ====================
@app.route('/favicon.ico')
def favicon_ico():
    """
    Algunos bots y navegadores piden /favicon.ico.
    Servimos el favicon real del sitio para evitar 404.
    """
    return redirect(url_for('static', filename='logos/favicon.ico'), code=301)

@app.route('/static/logos/logo-dra-shirley.png')
def logo_dra_shirley_png():
    """Fallback: evitar 404 si falta el logo PNG en /static/logos/."""
    return redirect(url_for('static', filename='favicon.svg'), code=302)

# Forzar mimetype correcto para WebP en URLs específicas usadas por <picture>.
# Algunos entornos/proxies sirven .webp como octet-stream; esto evita fallos de render/caché.
def _send_webp_or_jpg(webp_filename: str, jpg_filename: str):
    webp_path = os.path.join(app.static_folder, 'images', webp_filename)
    if os.path.exists(webp_path):
        return send_file(webp_path, mimetype='image/webp')
    jpg_path = os.path.join(app.static_folder, 'images', jpg_filename)
    if os.path.exists(jpg_path):
        return send_file(jpg_path, mimetype='image/jpeg')

    # Fallback: devolver un SVG simple en vez de 404/500
    from flask import make_response
    title = "Imagen no disponible"
    subtitle = f"{jpg_filename} / {webp_filename}"
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="630" viewBox="0 0 1200 630">
  <defs>
    <linearGradient id="g" x1="0" x2="1" y1="0" y2="1">
      <stop offset="0" stop-color="#F2E2E6"/>
      <stop offset="1" stop-color="#DBC4CA"/>
    </linearGradient>
  </defs>
  <rect width="1200" height="630" fill="url(#g)"/>
  <rect x="40" y="40" width="1120" height="550" rx="24" fill="#fff" opacity="0.85"/>
  <text x="80" y="160" font-family="Arial, sans-serif" font-size="48" fill="#4A4A4A">{title}</text>
  <text x="80" y="230" font-family="Arial, sans-serif" font-size="28" fill="#6B6B6B">{subtitle}</text>
  <text x="80" y="320" font-family="Arial, sans-serif" font-size="24" fill="#6B6B6B">
    Sube los archivos a /static/images/ para ver la imagen real.
  </text>
</svg>"""
    resp = make_response(svg)
    resp.headers["Content-Type"] = "image/svg+xml; charset=utf-8"
    resp.headers["Cache-Control"] = "no-store"
    return resp

@app.route('/static/images/97472.webp')
def image_97472_webp():
    return _send_webp_or_jpg('97472.webp', '97472.jpg')

@app.route('/static/images/dra-shirley-profesional.webp')
def image_dra_shirley_profesional_webp():
    return _send_webp_or_jpg('dra-shirley-profesional.webp', 'dra-shirley-profesional.jpg')

# ============================================================================
# GESTIÓN DE USUARIOS
# ============================================================================

@app.route('/admin/usuarios')
@login_required
def admin_usuarios():
    """Listar usuarios del sistema"""
    # Solo administradores pueden ver la lista de usuarios
    if current_user.perfil != 'Administrador':
        flash('No tienes permisos para acceder a esta sección', 'error')
        return redirect(url_for('admin'))
    
    conn = get_db_connection()
    usuarios = conn.execute('SELECT * FROM usuarios ORDER BY created_at DESC').fetchall()
    conn.close()
    
    return render_template('admin_usuarios.html', usuarios=usuarios)

@app.route('/admin/usuarios/nuevo', methods=['GET', 'POST'])
@login_required
def admin_usuarios_nuevo():
    """Crear nuevo usuario"""
    # Solo administradores pueden crear usuarios
    if current_user.perfil != 'Administrador':
        flash('No tienes permisos para acceder a esta sección', 'error')
        return redirect(url_for('admin'))
    
    if request.method == 'POST':
        nombre = sanitize_input(request.form.get('nombre', ''), 100)
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password_nuevo', '')  # Campo diferente para nuevo usuario
        perfil = request.form.get('perfil', '')
        
        # Validaciones
        if not nombre or not email or not password or not perfil:
            flash('Todos los campos son obligatorios', 'error')
            return redirect(url_for('admin_usuarios_nuevo'))
        
        if not validate_email(email):
            flash('Email inválido', 'error')
            return redirect(url_for('admin_usuarios_nuevo'))
        
        # Validación robusta de contraseña
        password_errors = validar_password_segura(password)
        if password_errors:
            flash(f'Contraseña no cumple los requisitos: {", ".join(password_errors)}', 'error')
            return redirect(url_for('admin_usuarios_nuevo'))
        
        if perfil not in ['Administrador', 'Nivel 2', 'Registro de Facturas']:
            flash('Perfil inválido', 'error')
            return redirect(url_for('admin_usuarios_nuevo'))
        
        # Verificar que el email no exista
        conn = get_db_connection()
        existe = conn.execute('SELECT id FROM usuarios WHERE email = %s', (email,)).fetchone()
        
        if existe:
            conn.close()
            flash('Ya existe un usuario con ese email', 'error')
            return redirect(url_for('admin_usuarios_nuevo'))
        
        # Crear usuario con contraseña temporal
        password_hash = generate_password_hash(password)
        conn.execute('''
            INSERT INTO usuarios (nombre, email, password_hash, perfil, activo, password_temporal)
            VALUES (%s, %s, %s, %s, 1, 1)
        ''', (nombre, email, password_hash, perfil))
        conn.commit()
        conn.close()
        
        # Enviar email de bienvenida si es usuario de facturación
        if perfil in ['Nivel 2', 'Registro de Facturas']:
            try:
                from email_templates import template_bienvenida_facturacion
                
                # Generar link del admin (usar el dominio de Railway o el actual)
                link_admin = request.url_root.rstrip('/') + url_for('admin')
                
                # Determinar si puede generar facturas
                puede_generar_facturas = (perfil == 'Nivel 2')
                
                # Generar HTML del email
                html_body = template_bienvenida_facturacion(
                    nombre=nombre,
                    email=email,
                    password_temporal=password,
                    link_admin=link_admin,
                    puede_generar_facturas=puede_generar_facturas
                )
                
                # Enviar email
                send_email(
                    destinatario=email,
                    asunto=f'🎉 Bienvenido al Sistema de Facturación - Dra. Shirley Ramírez',
                    cuerpo=html_body
                )
                
                flash(f'Usuario {nombre} creado exitosamente. Se ha enviado un email a {email} con las credenciales e instrucciones de acceso.', 'success')
            except Exception as e:
                print(f"Error al enviar email de bienvenida: {e}")
                flash(f'Usuario {nombre} creado exitosamente. Contraseña temporal: {password} (el usuario deberá cambiarla en el primer login). No se pudo enviar el email de bienvenida.', 'warning')
        else:
            flash(f'Usuario {nombre} creado exitosamente. Contraseña temporal: {password} (el usuario deberá cambiarla en el primer login)', 'success')
        
        return redirect(url_for('admin_usuarios'))
    
    return render_template('admin_usuarios_form.html', usuario=None)

@app.route('/admin/usuarios/<int:usuario_id>/editar', methods=['GET', 'POST'])
@login_required
def admin_usuarios_editar(usuario_id):
    """Editar usuario existente"""
    # Solo administradores pueden editar usuarios
    if current_user.perfil != 'Administrador':
        flash('No tienes permisos para acceder a esta sección', 'error')
        return redirect(url_for('admin'))
    
    conn = get_db_connection()
    usuario = conn.execute('SELECT * FROM usuarios WHERE id = %s', (usuario_id,)).fetchone()
    
    if not usuario:
        conn.close()
        flash('Usuario no encontrado', 'error')
        return redirect(url_for('admin_usuarios'))
    
    if request.method == 'POST':
        nombre = sanitize_input(request.form.get('nombre', ''), 100)
        email = request.form.get('email', '').strip().lower()
        perfil = request.form.get('perfil', '')
        activo = request.form.get('activo') == '1'
        cambiar_password = request.form.get('cambiar_password') == '1'
        password = request.form.get('password', '')
        enviar_email = request.form.get('enviar_email') == '1'
        
        # Validaciones
        if not nombre or not email or not perfil:
            flash('Nombre, email y perfil son obligatorios', 'error')
            return redirect(url_for('admin_usuarios_editar', usuario_id=usuario_id))
        
        if not validate_email(email):
            flash('Email inválido', 'error')
            return redirect(url_for('admin_usuarios_editar', usuario_id=usuario_id))
        
        if perfil not in ['Administrador', 'Nivel 2', 'Registro de Facturas']:
            flash('Perfil inválido', 'error')
            return redirect(url_for('admin_usuarios_editar', usuario_id=usuario_id))
        
        # No permitir que el usuario se desactive a sí mismo
        if usuario_id == current_user.id and not activo:
            flash('No puedes desactivar tu propia cuenta', 'error')
            return redirect(url_for('admin_usuarios_editar', usuario_id=usuario_id))
        
        # Verificar que el email no exista en otro usuario
        existe = conn.execute('SELECT id FROM usuarios WHERE email = %s AND id != %s',
                             (email, usuario_id)).fetchone()
        
        if existe:
            conn.close()
            flash('Ya existe otro usuario con ese email', 'error')
            return redirect(url_for('admin_usuarios_editar', usuario_id=usuario_id))
        
        # Actualizar usuario
        if cambiar_password and password:
            if len(password) < 8:
                flash('La contraseña debe tener al menos 8 caracteres', 'error')
                return redirect(url_for('admin_usuarios_editar', usuario_id=usuario_id))
            
            password_hash = generate_password_hash(password)
            conn.execute('''
                UPDATE usuarios 
                SET nombre = %s, email = %s, password_hash = %s, perfil = %s, activo = %s, password_temporal = 1
                WHERE id = %s
            ''', (nombre, email, password_hash, perfil, activo, usuario_id))
            
            # IMPORTANTE: Si el usuario tiene sesión activa, cerrarla automáticamente
            # Esto fuerza que use la nueva contraseña temporal
            from flask import session as flask_session
            from flask_login import logout_user
            
            # Si es el mismo usuario que está editando, cerrar su sesión
            if usuario_id == current_user.id:
                conn.commit()
                conn.close()
                logout_user()
                flash('Tu contraseña ha sido cambiada. Inicia sesión con la nueva contraseña temporal.', 'warning')
                return redirect(url_for('login'))
            
            # Si es otro usuario, invalidar su sesión (si existe)
            # Nota: Flask-Login no tiene una forma directa de cerrar sesiones de otros usuarios
            # Pero al marcar password_temporal=1, el sistema le pedirá cambiar contraseña en su próximo login
            
            # Enviar email con nueva contraseña si está marcado
            if enviar_email and EMAIL_CONFIGURED:
                def enviar_email_async():
                    try:
                        html = template_nueva_contrasena(nombre, email, password)
                        send_email_api(
                            to_email=email,
                            subject='🔐 Nueva Contraseña Temporal - Panel Administrativo',
                            html_content=html
                        )
                    except Exception as e:
                        print(f"Error al enviar email de nueva contraseña: {e}")
                
                # Enviar en segundo plano
                email_thread = threading.Thread(target=enviar_email_async)
                email_thread.start()
                
                flash(f'Usuario {nombre} actualizado exitosamente. Se ha enviado un email con la nueva contraseña.', 'success')
            else:
                flash(f'Usuario {nombre} actualizado exitosamente. Nueva contraseña configurada.', 'success')
        else:
            conn.execute('''
                UPDATE usuarios 
                SET nombre = %s, email = %s, perfil = %s, activo = %s
                WHERE id = %s
            ''', (nombre, email, perfil, activo, usuario_id))
            
            flash(f'Usuario {nombre} actualizado exitosamente', 'success')
        
        conn.commit()
        conn.close()
        
        return redirect(url_for('admin_usuarios'))
    
    conn.close()
    return render_template('admin_usuarios_form.html', usuario=usuario)

@app.route('/admin/usuarios/<int:usuario_id>/eliminar', methods=['POST'])
@login_required
def admin_usuarios_eliminar(usuario_id):
    """Eliminar usuario - DESHABILITADO POR SEGURIDAD"""
    flash('La eliminación de usuarios está deshabilitada por seguridad. Puedes desactivar usuarios en su lugar.', 'warning')
    return redirect(url_for('admin_usuarios'))

if __name__ == '__main__':
    # Inicializar base de datos
    init_db()
    create_sample_data()
    
    # Crear directorio de templates si no existe
    os.makedirs('templates', exist_ok=True)
    
    # Configuración para producción
    port = int(os.getenv('PORT', 5000))
    host = os.getenv('HOST', '0.0.0.0')
    debug = os.getenv('FLASK_ENV') != 'production'
    
    print("\n" + "="*60)
    print("🚀 SERVIDOR INICIADO")
    print("="*60)
    print(f"🌐 Entorno: {'PRODUCCIÓN' if not debug else 'DESARROLLO'}")
    print(f"🌐 Host: {host}:{port}")
    print(f"📧 Email ({EMAIL_PROVIDER or 'sin configurar'}): {'✅ SÍ' if EMAIL_CONFIGURED else '❌ NO'}")
    print(f"📄 PDF disponible: {'✅ SÍ' if REPORTLAB_AVAILABLE else '❌ NO'}")
    print(f"🔒 Seguridad: {'✅ ACTIVADA' if not debug else '⚠️ DESARROLLO'}")
    print("="*60 + "\n")

    
    
    
    
    app.run(debug=debug, host=host, port=port)
    
    

 
 
 
 
