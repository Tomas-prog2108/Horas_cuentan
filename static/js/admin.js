document.addEventListener("DOMContentLoaded", () => {
  // --- Mostrar "Grupo" solo si el tipo es estudiante ---
const rol = document.getElementById("rol");
const campoGrupo = document.getElementById("campo-grupo");
const grupo = document.getElementById("grupo");
const campoMeta = document.getElementById("campo-meta");
const meta = document.getElementById("horas_meta");

if (rol && campoGrupo && grupo && campoMeta && meta) {
  const sincronizar = () => {
    const esEstudiante = rol.value === "estudiante";
    campoGrupo.hidden = !esEstudiante;
    campoMeta.hidden = !esEstudiante;
    grupo.required = esEstudiante;
    meta.required = esEstudiante;     // oculto + required bloquearía el envío
  };
  rol.addEventListener("change", sincronizar);
  sincronizar();
}

  // --- Contraseña: ver / generar ---
  const pass = document.getElementById("contrasena");
  const btnVer = document.getElementById("btn-ver");
  const btnGenerar = document.getElementById("btn-generar");
  const ayuda = document.getElementById("ayuda-contrasena");

  // Sin caracteres confusos (0/O, 1/l/I)
  const alfabeto = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789";
  function generar(n = 10) {
    const valores = new Uint32Array(n);
    crypto.getRandomValues(valores);
    return Array.from(valores, (v) => alfabeto[v % alfabeto.length]).join("");
  }

  if (pass && btnVer && btnGenerar) {
    btnVer.addEventListener("click", () => {
      const visible = pass.type === "text";
      pass.type = visible ? "password" : "text";
      btnVer.textContent = visible ? "Ver" : "Ocultar";
    });

    btnGenerar.addEventListener("click", () => {
      pass.value = generar(10);
      pass.type = "text";
      btnVer.textContent = "Ocultar";
      if (ayuda) {
        ayuda.textContent =
          "Cópiala ahora y entrégala al usuario: después no se podrá ver, solo restablecer.";
      }
    });
  }
});

// --- Errores al eliminar (HTMX ignora las respuestas 4xx) ---
document.body.addEventListener("htmx:responseError", (e) => {
  alert(e.detail.xhr.responseText || "No se pudo completar la acción.");
});