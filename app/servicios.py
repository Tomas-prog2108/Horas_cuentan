import asyncpg

from app.repositorio import obtener_usuario_por_identificacion
from app.modelos import UsuarioEnBD
"""Revisar"""
from app.seguridad import DUMMY_HASH, get_password_hash, verify_password
from datetime import date, time
from decimal import ROUND_HALF_UP, Decimal
from fastapi import UploadFile
from starlette.concurrency import run_in_threadpool
from pathlib import Path
from uuid import uuid4
from app.config import DIRECTORIO_EVIDENCIAS
from app.repositorio import obtener_proyectos_del_estudiante, horas_acumuladas, insertar_horas, proyecto_inscrito_bloqueado, contar_inscritos, insertar_inscripcion, proyecto_para_inscripcion, actualizar_contrasena, actualizar_identificacion, crear_usuario, eliminar_usuario, guardar_perfil, obtener_usuario_completo


async def autenticar_usuario(
    conexion: asyncpg.Connection, identificacion: str, contrasena: str
) -> UsuarioEnBD | None:

    usuario = await obtener_usuario_por_identificacion(conexion, identificacion)

    hash_verificar = (
        usuario.contrasena_hasheada
        if usuario is not None
        else DUMMY_HASH
    )

    valido = verify_password(contrasena, hash_verificar)

    if usuario is None or not valido:
        return None 

    return usuario

"""Revisar"""


def _estado(obtenidas: float, totales: float, fecha_inicio: date) -> tuple[str, str]:
    """Devuelve (texto del badge, clase CSS)."""
    if obtenidas >= totales:
        return "Completado", "badge-done"
    if fecha_inicio > date.today():
        return "Pendiente", "badge-pending"
    return "En proceso", "badge-process"


async def resumen_mis_proyectos(conexion, estudiante_id: int) -> dict:
    filas = await obtener_proyectos_del_estudiante(conexion, estudiante_id)

    proyectos = []
    total_horas = 0.0
    total_obtenidas = 0.0
    completados = 0

    for f in filas:
        totales = float(f["horas_totales"])      # NUMERIC llega como Decimal
        obtenidas = float(f["horas_obtenidas"])
        estado, clase = _estado(obtenidas, totales, f["fecha_inicio"])

        proyectos.append({
            **f,
            "horas_totales": totales,
            "horas_obtenidas": obtenidas,
            "porcentaje": min(100, round(obtenidas / totales * 100)),
            "estado": estado,
            "estado_clase": clase,
        })

        total_horas += totales
        total_obtenidas += min(obtenidas, totales)   # no cuenta horas de más
        if estado == "Completado":
            completados += 1

    return {
        "proyectos": proyectos,
        "stats": {
            "inscritos": len(proyectos),
            "obtenidas": total_obtenidas,
            "totales": total_horas,
            "pendientes": total_horas - total_obtenidas,
            "completados": completados,
        },
    }

MAX_BYTES = 10 * 1024 * 1024
FIRMAS = {
    ".jpg": b"\xff\xd8\xff",
    ".jpeg": b"\xff\xd8\xff",
    ".png": b"\x89PNG\r\n\x1a\n",
    ".pdf": b"%PDF",
}


class ErrorRegistroHoras(Exception):
    """Regla de negocio incumplida; el mensaje se puede mostrar al profesor."""


def calcular_horas(inicio: time, fin: time) -> Decimal:
    minutos = (fin.hour * 60 + fin.minute) - (inicio.hour * 60 + inicio.minute)
    if minutos <= 0:
        raise ErrorRegistroHoras(
            "La hora de finalización debe ser posterior a la de inicio."
        )
    return (Decimal(minutos) / 60).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


async def _leer_evidencia(evidencia: UploadFile | None) -> tuple[bytes, str] | None:
    if evidencia is None or not evidencia.filename:
        return None  # sin archivo: la evidencia es opcional

    ext = Path(evidencia.filename).suffix.lower()
    firma = FIRMAS.get(ext)
    if firma is None:
        raise ErrorRegistroHoras("La evidencia debe ser JPG, PNG o PDF.")

    contenido = await evidencia.read(MAX_BYTES + 1)
    if len(contenido) > MAX_BYTES:
        raise ErrorRegistroHoras("La evidencia supera los 10 MB.")
    if not contenido.startswith(firma):
        raise ErrorRegistroHoras("El contenido del archivo no coincide con su extensión.")
    return contenido, ext


async def registrar_horas_estudiante(
    conexion,
    *,
    profesor_id: int,
    estudiante_id: int,
    proyecto_id: int,
    fecha: date,
    hora_inicio: time,
    hora_fin: time,
    observaciones: str,
    evidencia: UploadFile | None,
) -> None:
    if fecha > date.today():
        raise ErrorRegistroHoras("La fecha no puede ser futura.")

    cantidad = calcular_horas(hora_inicio, hora_fin)
    archivo = await _leer_evidencia(evidencia)

    ruta_guardada: Path | None = None
    try:
        async with conexion.transaction():
            proyecto = await proyecto_inscrito_bloqueado(
                conexion, proyecto_id, profesor_id, estudiante_id
            )
            if proyecto is None:
                raise ErrorRegistroHoras(
                    "El estudiante no está inscrito en ese proyecto, "
                    "o el proyecto no es tuyo."
                )

            acumuladas = await horas_acumuladas(conexion, estudiante_id, proyecto_id)
            restantes = proyecto["horas_otorgadas"] - acumuladas
            if cantidad > restantes:
                raise ErrorRegistroHoras(
                    f"Excede las horas del proyecto: al estudiante le quedan "
                    f"{restantes:.2f} h y este registro es de {cantidad:.2f} h."
                )

            nombre_archivo = None
            if archivo is not None:
                contenido, ext = archivo
                nombre_archivo = f"{uuid4().hex}{ext}"
                ruta_guardada = DIRECTORIO_EVIDENCIAS / nombre_archivo
                DIRECTORIO_EVIDENCIAS.mkdir(parents=True, exist_ok=True)
                await run_in_threadpool(ruta_guardada.write_bytes, contenido)

            await insertar_horas(
                conexion, estudiante_id, profesor_id, proyecto_id,
                cantidad, fecha, hora_inicio, hora_fin,
                observaciones.strip() or None, nombre_archivo,
            )
    except Exception:

        if ruta_guardada is not None:
            ruta_guardada.unlink(missing_ok=True)
        raise

class ErrorInscripcion(Exception):
    """Regla incumplida; el mensaje se muestra al estudiante."""

    def __init__(self, mensaje: str, status_code: int = 400):
        super().__init__(mensaje)
        self.status_code = status_code


async def inscribir_estudiante(conexion, estudiante_id: int, proyecto_id: int) -> None:
    async with conexion.transaction():
        proyecto = await proyecto_para_inscripcion(conexion, proyecto_id)
        if proyecto is None or proyecto["estado"] != "activo":
            raise ErrorInscripcion("Este proyecto no está disponible.", 404)

        inscritos = await contar_inscritos(conexion, proyecto_id)
        if inscritos >= proyecto["cupos"]:
            raise ErrorInscripcion("Ya no quedan cupos en este proyecto.", 409)

        nuevo = await insertar_inscripcion(conexion, estudiante_id, proyecto_id)
        if nuevo is None:
            raise ErrorInscripcion("Ya estás inscrito en este proyecto.", 409)




ROLES = ("estudiante", "profesor", "administrador")


class ErrorUsuario(Exception):
    """Regla incumplida; el mensaje se muestra al administrador."""

    def __init__(self, mensaje: str, status_code: int = 422):
        super().__init__(mensaje)
        self.status_code = status_code


def _limpiar(identificacion: str, nombre: str, grupo: str | None) -> tuple[str, str, str | None]:
    identificacion = identificacion.strip()
    nombre = " ".join(nombre.split())            # quita espacios dobles
    grupo = (grupo or "").strip() or None
    return identificacion, nombre, grupo


def _validar(
    rol: str, identificacion: str, nombre: str, grupo: str | None,
    contrasena: str, *, exigir_contrasena: bool,
) -> None:
    if rol not in ROLES:
        raise ErrorUsuario("Selecciona un tipo de usuario válido.")
    if not (4 <= len(identificacion) <= 40) or not identificacion.isalnum():
        raise ErrorUsuario("El documento debe tener entre 4 y 40 caracteres, solo letras y números.")
    if not nombre or len(nombre) > 100:
        raise ErrorUsuario("El nombre es obligatorio (máximo 100 caracteres).")
    if rol == "estudiante" and (not grupo or len(grupo) > 10):
        raise ErrorUsuario("El grupo es obligatorio para estudiantes (máximo 10 caracteres).")
    if exigir_contrasena or contrasena:
        if not (8 <= len(contrasena) <= 128):
            raise ErrorUsuario("La contraseña debe tener entre 8 y 128 caracteres.")


async def crear_usuario_con_perfil(
    conexion, *, rol: str, identificacion: str, nombre: str,
    grupo: str | None, contrasena: str, horas_meta: str | int | None = "",   # ← nueva
) -> None:
    rol = rol.strip()
    identificacion, nombre, grupo = _limpiar(identificacion, nombre, grupo)
    _validar(rol, identificacion, nombre, grupo, contrasena, exigir_contrasena=True)
    meta = _validar_meta(rol, horas_meta)                                     # ← nueva
    if rol != "estudiante":
        grupo = None

    hash_ = await run_in_threadpool(get_password_hash, contrasena)

    try:
        async with conexion.transaction():
            usuario = await crear_usuario(
                conexion,
                identificacion=identificacion,
                contrasena_hasheada=hash_,
                rol=rol,
            )
            await guardar_perfil(conexion, rol, usuario.id, nombre, grupo, meta)
    except asyncpg.UniqueViolationError:
        raise ErrorUsuario("Ya existe un usuario con ese documento.", 409) from None


async def actualizar_usuario_con_perfil(
    conexion, usuario_id: int, *, identificacion: str, nombre: str,
    grupo: str | None, contrasena: str, horas_meta: str | int | None = "",    # ← nueva
) -> None:
    actual = await obtener_usuario_completo(conexion, usuario_id)
    if actual is None:
        raise ErrorUsuario("El usuario no existe.", 404)

    rol = actual["rol"]                          # el rol sale de la base, no del formulario
    identificacion, nombre, grupo = _limpiar(identificacion, nombre, grupo)
    _validar(rol, identificacion, nombre, grupo, contrasena, exigir_contrasena=False)
    meta = _validar_meta(rol, horas_meta)                                     # ← nueva
    if rol != "estudiante":
        grupo = None


    hash_ = await run_in_threadpool(get_password_hash, contrasena) if contrasena else None

    try:
        async with conexion.transaction():
            if identificacion != actual["identificacion"]:
                await actualizar_identificacion(conexion, usuario_id, identificacion)
            await guardar_perfil(conexion, rol, usuario_id, nombre, grupo, meta)
            if hash_ is not None:
                await actualizar_contrasena(conexion, usuario_id, hash_)
    except asyncpg.UniqueViolationError:
        raise ErrorUsuario("Ya existe otro usuario con ese documento.", 409) from None


async def eliminar_usuario_admin(conexion, usuario_id: int, admin_id: int) -> None:
    if usuario_id == admin_id:
        raise ErrorUsuario("No puedes eliminar tu propia cuenta.", 409)
    try:
        eliminado = await eliminar_usuario(conexion, usuario_id)
    except asyncpg.ForeignKeyViolationError:
        raise ErrorUsuario(
            "No se puede eliminar: este profesor tiene proyectos u horas registradas "
            "a su nombre. Elimina sus proyectos primero.",
            409,
        ) from None
    if not eliminado:
        raise ErrorUsuario("El usuario no existe.", 404)


# Metas permitidas: la clave es el valor que se guarda en estudiantes.horas_meta
METAS_HORAS = {
    40: "Media técnica",
    80: "Académico (sin media técnica)",
}


def _validar_meta(rol: str, horas_meta: str | int | None) -> int | None:
    """Solo aplica a estudiantes: debe ser una de las metas permitidas."""
    if rol != "estudiante":
        return None
    try:
        meta = int(horas_meta)
    except (TypeError, ValueError):
        raise ErrorUsuario(
            "Selecciona si el estudiante es de media técnica o académico."
        ) from None
    if meta not in METAS_HORAS:
        raise ErrorUsuario("La meta de horas no es válida. Elige una de las opciones.")
    return meta

