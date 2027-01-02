# JLG AI

Asistente con Gemini: cuentas de usuario, conversaciones guardadas, memoria del usuario,
micrófono (voz a texto), lectura en voz alta, adjuntar imágenes/PDF, interfaz oscura tipo Gemini.

## Usarlo en tu PC (con ngrok)
1. Copia `.env.example` como `api.env` y pon tu `GEMINI_API_KEY` (ya lo tienes).
2. **Windows:** doble clic en `iniciar.bat`.
   **Mac / Linux:** abre una terminal en esta carpeta y ejecuta `./iniciar.sh`
   (ngrok en Mac: `brew install ngrok`; en Linux: https://ngrok.com/download).
3. Abre http://localhost:5000 o la URL `https://...ngrok-free.app` que muestra ngrok.
4. La **primera cuenta que crees es la de administrador** (y recibe el historial antiguo).
   Luego, si no quieres que otros se registren, pon `ALLOW_REGISTRATION=0` en `api.env`.

**URL fija:** en dashboard.ngrok.com → Domains reclama tu dominio gratis y ponlo en `api.env` como
`NGROK_DOMAIN=tu-nombre.ngrok-free.app`. Así la dirección no cambia cada vez que arrancas.

El micrófono necesita HTTPS (ngrok ya lo da) o localhost.
"Abre YouTube", "abre la calculadora", "abre VS Code"... funcionan en Windows, Mac y Linux
(solo en tu propio equipo y solo para el admin). Si una app no está instalada, te lo dice.

## Subirlo a un servidor (siempre encendido, sin tu PC)
**Render** (servidor gratis) + **Supabase** (base de datos Postgres gratis).
1. Supabase → New project → botón **Connect** → copia la cadena **Session pooler**
   (empieza por `postgresql://postgres.xxxx:...@aws-...pooler.supabase.com:5432/postgres`)
   y cambia `[YOUR-PASSWORD]` por la contraseña de la base de datos.
2. Pasa tus datos actuales: `DESTINO_URL="esa-cadena" .venv-unix/bin/python migrar_datos.py`
3. Render → New → **Blueprint** → elige el repo `JLG_AI` (usa `render.yaml`).
4. Rellena `GEMINI_API_KEY` y `DATABASE_URL` (la misma cadena de Supabase). Listo.

En el plan gratis la app se duerme tras ~15 min sin uso y tarda ~1 min en despertar.
En el servidor la función de abrir aplicaciones queda desactivada (no hay escritorio).

## Variables (api.env)
Mira `.env.example`: modelo, modelos de respaldo, tiempo de espera, registro abierto, búsqueda en Google.

## DeepSeek y Grok
En la barra de arriba elige el motor **DeepSeek** o **Grok**: aparece una barra con el estado de la API
(clave configurada o no), el modelo, el botón **Probar API** (comprueba clave y saldo y lista los modelos)
y los enlaces para conseguir la clave. La clave va en `api.env`;
en Render ponla en *Environment* (`DEEPSEEK_API_KEY`, `XAI_API_KEY`). Sin clave o sin saldo, responde Gemini.
Las capturas de pantalla siempre las lee Gemini, porque estos modelos no ven imágenes.

## Modo Cupido
Personalidad **💘 Cupido**: pega una captura del chat (Ctrl+V) o cuenta qué pasó. Elige el tono
(los 5 o uno solo), la app donde hablas y atajos como Primer mensaje, Pedir cita, Rescate o ¿Le gusto?.
Cada opción sale con su botón **Copiar**.

## En el celular
La web se instala como app (Añadir a pantalla de inicio). «Hablar con JLG» abre el modo voz; las acciones del teléfono (WhatsApp,
llamar, mapas, YouTube) las prepara `accion_movil` en `app.py` y la persona da el último toque. `static/sw.js` solo recibe lo que se
comparte desde otras apps. Con la app cerrada no escucha «Oye JLG»: los navegadores no lo permiten.

## Instalar el asistente en otra PC
La web ofrece la descarga en `/asistente`. El ZIP se arma con la lista cerrada `ARCHIVOS_ASISTENTE` de `app.py`, sin claves ni datos.
`INSTALAR.bat` lo copia a la carpeta «JLG IA» del usuario, instala Python si falta, y pide el nombre y una clave propia de Gemini.
Abrirlo de nuevo con una versión más reciente actualiza sin borrar nada. `DESINSTALAR.bat` lo quita.

### Reportes de problemas
Clic derecho en la esfera → «Reportar un problema…», o «reporta un problema». La persona ve el texto exacto antes de enviarlo; del registro
solo salen líneas técnicas ya limpias (`reportar.py`). Llegan sin cuenta ni nombre a `/reportes`, que solo ve la cuenta administradora.

### Publicar una versión nueva del asistente
Sube el número de `version.json` y resume las novedades en una frase (JLG la lee en voz alta). Sin cambiar el número, nadie recibe la
actualización. Cada asistente mira `/asistente/version` una vez al día y pregunta antes de instalar; también con «busca actualizaciones»
o desde la esfera. `actualizar.py` comprueba la descarga, guarda la versión anterior y la recupera si la nueva no arranca. La copia con
`.git` no se actualiza sola.

## Asistente de voz en segundo plano (Windows)
Ejecuta `activar_inicio.bat` una vez. Al iniciar sesión en Windows, JLG IA te saluda con la hora y tus pendientes y
queda atento, sin navegador ni ventana: solo una esfera en la esquina.
- Di «Oye JLG» y la orden o la pregunta. Tras responder escucha unos 6 segundos más, sin repetir la frase (se quita con clic derecho).
  Una voz lejana se ignora, y a las 12 respuestas seguidas hay que volver a decir «Oye JLG».
- Para interrumpirla mientras habla: «espera», «para», «basta», «silencio», «cállate» o «detente», algo más fuerte que su voz.
- Esfera: clic para hablar o callarlo, arrastrar para moverla, clic derecho para silenciar el micrófono o cerrar.
- «Oye JLG» se reconoce en esta PC. Lo que digas después va a Gemini si hace falta para entenderlo o responder.
- Arranca con una tarea programada, «JLG IA asistente», para no esperar a los demás programas de inicio.
- Usa la cuenta administradora de esta PC. No abre ningún puerto. Para quitarlo, `quitar_inicio.bat`; fallos en `asistente.log`.

Órdenes: «pon una canción de… en YouTube», «busca… en Google», «abre AutoCAD», «busca mi informe de historia» y luego «abre el dos», «abre descargas», «pon Brave a la izquierda»,
«minimiza todo», «brillo al 40», «volumen al 20», «haz una captura», «recuérdame en 10 minutos…»,
«abre el bloc de notas y escribe comprar pan». Al escribir nunca pulsa enviar.

Ver la pantalla: «qué dice este error», «explícame esto», «resúmeme esta página», «qué le respondo». Mira la ventana de delante (o
«toda la pantalla») solo cuando se lo pides, con una consulta a Gemini y sin guardar la imagen; las que parecen de banco o contraseñas
no las envía. Si propone un mensaje, «escríbelo» o «cópialo».

Rutinas: «crea la rutina modo estudio» y dicta los pasos («cierra Discord, abre Word, pon música tranquila y avísame en 50 minutos»).
Se guardan con un «sí» en `rutinas_asistente.json` y se usan diciendo «modo estudio», sin gastar consultas. También «qué rutinas tengo»,
«qué hace modo estudio» y «borra la rutina modo estudio». Cerrar programas y apagar piden un «sí» cada vez; mandar mensajes o tocar
archivos no se puede meter en una rutina.

Avisos: «qué avisos tengo», «cancela el aviso de tomar agua», «cancela el aviso de modo estudio» o «cancela todos los avisos».

Laptop y celular: en la web, menú → «Mi laptop» → «Pedir código»; en la laptop, clic derecho en la esfera → «Conectar con mi celular…». Desde el
celular, «pon modo estudio en mi laptop» o el panel; desde la laptop, «manda esto a mi celular» (lo copiado), «manda la última respuesta…» o
«manda a mi celular comprar pan». La laptop pregunta a la web cada 12 s (`movil.py`), sin abrir puertos, y solo acepta la lista `REMOTAS`: nada que
pida un «sí», ni archivos, ni pantalla. Las órdenes viven en memoria del servidor (`enlace.py`), así que la web debe tener un solo proceso.

Encargos de varios pasos: «prepárame un resumen de Machu Picchu en Word», «resume mis apuntes de historia y recuérdame
repasarlos». Trabaja en segundo plano y avisa al terminar; «cómo vas» y «cancela la tarea» funcionan mientras tanto. Lo que crea
va a Documentos, carpeta JLG IA. Tope de 12 pasos (`PASOS_AUTONOMO`). Tras leer un archivo tuyo, ese encargo ya no usa internet.

Con confirmación: «borra el archivo…», «mueve… a documentos», «cambia el nombre de…», «cierra Word», «apaga la laptop en 10 minutos»,
«dile a mamá por WhatsApp que…» (antes, «guarda el número de mamá»). JLG dice qué va a hacer y espera tu «sí»; con «no», silencio
o cualquier otra cosa, no hace nada. Lo borrado va a la papelera. Un apagado en marcha se anula con «cancela».
