from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse

from app.dependencias import Administrador_Depend, ConexionDepend
from app.repositorio import (
    contar_usuarios_por_rol,
    listar_usuarios,
    obtener_usuario_completo,
)
from app.servicios import (
    ROLES,
    ErrorUsuario,
    METAS_HORAS,
    actualizar_usuario_con_perfil,
    crear_usuario_con_perfil,
    eliminar_usuario_admin,
)
from app.vistas import templates

router = APIRouter(prefix="/administrador")

MENSAJES = {
    "creado": "Usuario creado correctamente.",
    "editado": "Cambios guardados correctamente.",
}


def _formulario(request, usuario, *, modo, valores, error=None, status_code=200, usuario_id=None):
    nuevo = modo == "crear"
    return templates.TemplateResponse(
        request=request,
        name="form_usuario.html",
        context={
            "usuario": usuario,
            "modo": modo,
            "titulo": "Nuevo usuario" if nuevo else "Editar usuario",
            "accion": (
                "/administrador/usuarios/nuevo" if nuevo
                else f"/administrador/usuarios/{usuario_id}/editar"
            ),
            "valores": valores,
            "error": error,
            "valores": valores,
            "metas": METAS_HORAS,      # ← nueva
            "error": error,
        },
        status_code=status_code,
    )


@router.get("")
async def panel_administrador(
    request: Request,
    usuario: Administrador_Depend,
    conexion: ConexionDepend,
    q: str = "",
    rol: str = "",
    ok: str = "",
):
    if rol not in ("", *ROLES):
        rol = ""
    return templates.TemplateResponse(
        request=request,
        name="panel_administrador.html",
        context={
            "usuario": usuario,
            "usuarios": await listar_usuarios(conexion, q.strip(), rol),
            "conteo": await contar_usuarios_por_rol(conexion),
            "q": q,
            "rol": rol,
            "mensaje": MENSAJES.get(ok),
        },
    )


# "nuevo" va antes de cualquier ruta con {usuario_id}
@router.get("/usuarios/nuevo")
async def formulario_nuevo(
    request: Request, usuario: Administrador_Depend, rol: str = ""
):
    return _formulario(
        request, usuario, modo="crear",
        valores={"rol": rol if rol in ROLES else ""},
    )


@router.post("/usuarios/nuevo")
async def guardar_nuevo(
    request: Request,
    usuario: Administrador_Depend,
    conexion: ConexionDepend,
    rol: Annotated[str, Form()],
    identificacion: Annotated[str, Form()],
    nombre: Annotated[str, Form()],
    contrasena: Annotated[str, Form()],
    grupo: Annotated[str, Form()] = "",
    horas_meta: Annotated[str, Form()] = "",                    # ← nuevo
):
    try:
        await crear_usuario_con_perfil(
            conexion, rol=rol, identificacion=identificacion,
            nombre=nombre, grupo=grupo, contrasena=contrasena,
            horas_meta=horas_meta,                              # ← nuevo
        )
    except ErrorUsuario as e:
        return _formulario(
            request, usuario, modo="crear", error=str(e), status_code=e.status_code,
            valores={"rol": rol, "identificacion": identificacion, "nombre": nombre,
                     "grupo": grupo, "horas_meta": horas_meta},   # ← nuevo
        )
    return RedirectResponse("/administrador?ok=creado", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/usuarios/{usuario_id}/editar")
async def formulario_editar(
    usuario_id: int, request: Request,
    usuario: Administrador_Depend, conexion: ConexionDepend,
):
    editado = await obtener_usuario_completo(conexion, usuario_id)
    if editado is None:
        raise HTTPException(status_code=404, detail="Usuario no encontrado.")
    return _formulario(
        request, usuario, modo="editar", usuario_id=usuario_id,
        valores={
            "rol": editado["rol"],
            "identificacion": editado["identificacion"],
            "nombre": editado["nombre"] or "",
            "grupo": editado["grupo"] or "",
            "horas_meta": editado["horas_meta"] or "",          # ← nueva
        },
    )


@router.post("/usuarios/{usuario_id}/editar")
async def guardar_edicion(
    usuario_id: int,
    request: Request,
    usuario: Administrador_Depend,
    conexion: ConexionDepend,
    identificacion: Annotated[str, Form()],
    nombre: Annotated[str, Form()],
    grupo: Annotated[str, Form()] = "",
    contrasena: Annotated[str, Form()] = "",
    horas_meta: Annotated[str, Form()] = "",                    # ← nuevo
):
    editado = await obtener_usuario_completo(conexion, usuario_id)
    if editado is None:
        raise HTTPException(status_code=404, detail="Usuario no encontrado.")
    try:
        await actualizar_usuario_con_perfil(
            conexion, usuario_id, identificacion=identificacion,
            nombre=nombre, grupo=grupo, contrasena=contrasena,
            horas_meta=horas_meta,                              # ← nuevo
        )
    except ErrorUsuario as e:
        return _formulario(
            request, usuario, modo="editar", usuario_id=usuario_id,
            error=str(e), status_code=e.status_code,
            valores={"rol": editado["rol"], "identificacion": identificacion,
                     "nombre": nombre, "grupo": grupo,
                     "horas_meta": horas_meta},                 # ← nuevo
        )
    return RedirectResponse("/administrador?ok=editado", status_code=status.HTTP_303_SEE_OTHER)


@router.delete("/usuarios/{usuario_id}")
async def borrar_usuario(
    usuario_id: int, usuario: Administrador_Depend, conexion: ConexionDepend
):
    try:
        await eliminar_usuario_admin(conexion, usuario_id, usuario.id)
    except ErrorUsuario as e:
        return PlainTextResponse(str(e), status_code=e.status_code)
    return HTMLResponse("")   # 200 vacío: HTMX quita la fila