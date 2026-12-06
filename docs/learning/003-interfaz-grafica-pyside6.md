# La interfaz gráfica de ft_otp (bonus): `gui.py` con PySide6

> Fecha: 2026-12-06 · Cambios cubiertos: `src/ft_otp/gui.py` (fichero nuevo, sin confirmar sobre `43403c8`), con lo imprescindible de `app.show_gui`, `totp.py` y `tests/test_gui.py` para entenderlo.

## 1. ¿Qué se ha implementado?

`./ft_otp -i` abre una ventana que hace lo mismo que la línea de comandos, pero con botones:

| En la ventana | Equivale a | Funciones del núcleo que llama |
|---|---|---|
| Fila **Generate seed** (caja de texto + `Browse…`) | `-g key.hex` | `key_manager.read_seed`, `stored_key_exists`, `save_seed` |
| Fila **Key file** (caja de texto + `Browse…`) | `-k ft_otp.key` | `key_manager.get_seed` |
| El código grande y "Next code in N s" | la salida de `-k`, refrescada cada segundo | `totp.totp`, `totp.seconds_left` |
| Botón **Show QR code** | (solo en la GUI) | `totp.provisioning_uri` + la librería `segno` |
| Botón **Reset** | `--reset` | `key_manager.reset_status`, `reset` |

Al abrirse, la ventana intenta cargar directamente el `ft_otp.key` del proyecto. Si funciona, el código aparece sin hacer nada más.

La idea importante: **`gui.py` no contiene lógica criptográfica ni de ficheros**. Es una segunda "cara" del mismo núcleo que usa `app.py`. Esto cumple el principio de diseño del proyecto (ver `CLAUDE.md`): los módulos del núcleo nunca imprimen ni preguntan; devuelven valores o lanzan `KeyManagerError`, y cada interfaz decide cómo mostrarlo.

```
          ┌──────────── app.py (CLI: logging, menús curses, códigos de salida)
núcleo ───┤
          └──────────── gui.py (ventana: etiquetas, diálogos, temporizador)
key_manager.py · secret.py · file_validation.py · totp.py
```

Esta lección supone que conoces lo básico de PySide6 de la [lección 002, sección 13](002-conceptos-criptografia-otp.md#13-pyside6-primer-contacto) (`QApplication`, widgets, señales y slots). Aquí lo profundizamos con el código real. Aviso: aquella sección se escribió cuando PySide6 aún no estaba instalado; ahora sí lo está (`PySide6_Essentials==6.12.1`, `segno==1.6.6` en `requirements.txt`).

---

## 2. Tecnologías y conceptos implicados

Van en orden: cada uno se apoya en el anterior.

### 2.1. Programación dirigida por eventos (*event-driven programming*)

Un programa de terminal como `-k` es una **receta**: empieza, hace los pasos en orden y termina. Una ventana no puede funcionar así, porque no sabe cuándo pulsarás un botón ni cuál. Por eso funciona al revés:

1. Primero **prepara** la ventana: crea los widgets y dice "cuando pase X, llama a esta función".
2. Después entra en el **bucle de eventos** (*event loop*), con `application.exec()` en `gui.run`. A partir de ahí es Qt quien manda: espera a que ocurra algo (un clic, una tecla, que venza un temporizador) y llama a la función que registraste.
3. Cuando se cierra la ventana, `exec()` termina y devuelve un código de salida.

> Analogía (solo como ayuda): la versión de terminal es un cocinero que sigue una receta de principio a fin. La GUI es un camarero que espera en la barra y atiende cada pedido cuando llega. La diferencia técnica real es **quién controla el orden**: en la GUI no lo controla tu código, sino el bucle de Qt.

Consecuencia práctica: **ninguna función de `MainWindow` puede tardar mucho**. Mientras se ejecuta una, el bucle está parado y la ventana no se repinta. Aquí no es un problema, porque descifrar y calcular un HMAC son operaciones instantáneas.

### 2.2. Widgets y la relación padre-hijo

Un *widget* (componente visual) es cualquier elemento de la ventana: `QLabel` (texto o imagen), `QLineEdit` (caja de texto de una línea), `QPushButton` (botón). `MainWindow` hereda de **`QMainWindow`**, la clase de Qt para la ventana principal. Una `QMainWindow` tiene un hueco central donde se coloca **un** widget con `setCentralWidget(central)`, y todo lo demás va dentro de ese widget.

Qt organiza los objetos en un **árbol padre-hijo**: cuando se destruye el padre, se destruyen sus hijos. Por eso se escribe `QTimer(self)`: el temporizador es hijo de la ventana y vive lo mismo que ella. Los widgets que se meten en un layout pasan a ser hijos del widget de ese layout.

Esto explica por qué algunos widgets se guardan como atributos (`self.hex_status`, `self.otp_label`…) y otros son variables locales (`browse_hex`, `reset_button`, `central`):

- **Atributo `self.x`**: el código necesita volver a tocar ese widget más tarde, por ejemplo para cambiarle el texto. Los tests también lo leen.
- **Variable local**: se configura una vez y basta. No desaparece al terminar `__init__` porque su padre en Qt la mantiene viva.

### 2.3. Layouts: colocar sin coordenadas

Un *layout* (disposición) coloca los widgets automáticamente. Así no hay que calcular posiciones en píxeles. `gui.py` usa tres:

- **`QVBoxLayout`**: apila los widgets de arriba abajo. Es el esqueleto de la ventana.
- **`QHBoxLayout`**: los pone en fila, de izquierda a derecha. Se usa en la fila inferior de botones.
- **`QGridLayout`**: una cuadrícula de filas y columnas. `rows.addWidget(w, fila, columna)` coloca un widget en una celda. La forma con cinco argumentos, `addWidget(w, fila, columna, filas_que_ocupa, columnas_que_ocupa)`, permite que ocupe varias celdas.

`addStretch()` añade un "muelle" invisible que se estira para ocupar el espacio sobrante. Varios muelles se reparten ese espacio, lo que sirve para centrar el código en vertical.

### 2.4. Señales y slots

Es la forma de decir "cuando pase X, llama a esta función" (paso 1 de 2.1). Un objeto de Qt **emite una señal** cuando ocurre algo, y con `.connect(funcion)` conectas esa señal a una función (el *slot*). En `gui.py` hay cuatro tipos de conexión:

| Señal | Cuándo se emite | Conectada a |
|---|---|---|
| `QLineEdit.returnPressed` | se pulsa Enter en la caja | `generate_from_box` / `load_from_box` |
| `QPushButton.clicked` | se hace clic en el botón | `browse_hex`, `browse`, `qr_clicked`, `reset_clicked` |
| `QTimer.timeout` | vence el temporizador (cada 1000 ms) | `refresh` |

Fíjate en que se pasa `self.refresh` **sin paréntesis**. Se entrega la función (un *bound method*, un método ya ligado a esta ventana) para que Qt la llame después. Si se escribiera `self.refresh()`, se llamaría en ese mismo momento y se conectaría su resultado (`None`).

Los tests aprovechan que las señales se pueden emitir a mano: `window.timer.timeout.emit()` simula "ha pasado un segundo" sin esperar de verdad (`tests/test_gui.py:609-621`).

### 2.5. Diálogos modales

Un diálogo **modal** es una ventana que bloquea la principal hasta que la respondes. Qt ofrece funciones estáticas que crean el diálogo, lo muestran, **esperan** la respuesta y la devuelven:

- `QMessageBox.question(padre, título, texto, botones, botón_por_defecto)` devuelve el botón pulsado.
- `QMessageBox.information(...)` / `QMessageBox.warning(...)` solo informan; la de `warning` lleva icono de aviso.
- `QFileDialog.getOpenFileName(padre, título, carpeta_inicial, filtro)` devuelve una tupla `(ruta, filtro_elegido)`. Si el usuario cancela, `ruta` es `""`.

Desde el punto de vista de tu código, `self.ask(...)` funciona como un `input()`: la línea no termina hasta que el usuario contesta. Así el flujo de "¿reemplazar?" se escribe en orden, igual que en `app.store_key` con `run_menu`.

### 2.6. Inyección de dependencias: el reloj como parámetro

La **inyección de dependencias** (*dependency injection*) consiste en que una pieza **recibe desde fuera** algo que necesita, en vez de buscarlo ella misma. El código TOTP depende de la hora. Si `MainWindow` llamara a `time.time()` directamente, un test no podría saber qué código esperar, porque la hora cambia en cada ejecución.

Por eso el constructor recibe el reloj:

```python
clock: Callable[[], float] = time.time,
```

`Callable[[], float]` es una anotación de tipo que significa "algo que se llama sin argumentos y devuelve un `float`". En uso normal es `time.time`. En los tests es un `FakeClock` que se adelanta a mano (`tests/test_gui.py:26-33`). El núcleo sigue el mismo principio: `totp.totp(key, unix_time)` recibe la hora; nunca la lee él.

### 2.7. Cuatro detalles de Python que aparecen en el fichero

1. **Los valores por defecto se evalúan una sola vez, al definir la función.** Escribir `def __init__(self, key_path=key_manager.SEED_PATH)` copiaría la ruta *en el momento de importar el módulo*. Los tests cambian `key_manager.SEED_PATH` a una carpeta temporal después, y la ventana seguiría usando la ruta real. Por eso el valor por defecto es `None` y la ruta se lee al ejecutar:

   ```python
   # Read SEED_PATH now, not as a default argument: tests redirect it.
   self.load_key(key_path or key_manager.SEED_PATH)
   ```

   `a or b` devuelve `a` si es "verdadero" y `b` si no lo es (y `None` no lo es). El proyecto ya tropezó con este fallo una vez en `_write_atomic` (está en `MEMORY.md`, "Pitfalls").

2. **`try / except / else`**: el bloque `else` se ejecuta **solo si no hubo excepción**. En `load_key` separa con claridad "falló" de "funcionó", y deja dentro del `try` únicamente la línea que puede fallar.

3. **Desempaquetado con `*`**: `self.setFixedSize(*WINDOW_SIZE)` convierte la tupla `(600, 760)` en dos argumentos, `setFixedSize(600, 760)`. Y `[RESET_FAILED, *(f"- {f}" for f in failures)]` mete en la lista el título seguido de cada elemento del generador.

4. **`_` como nombre descartable**: en `name, _ = QFileDialog.getOpenFileName(...)`, el segundo valor (el filtro elegido) no interesa. `_` indica que se ignora a propósito.

### 2.8. Un QR que nunca toca el disco

La [lección 002, sección 7](002-conceptos-criptografia-otp.md#7-el-formato-otpauth-y-el-código-qr) explica el formato `otpauth://` (*Key URI*): un enlace con la semilla en base32 que las apps autenticadoras (Google Authenticator, Aegis…) leen desde un QR. En el código se usan tres piezas:

- **`segno`**: librería que genera el QR a partir de un texto. Está permitida por el subject, porque no es una librería de TOTP.
- **`io.BytesIO`**: un "fichero" que vive en memoria. `segno` cree que escribe un PNG en un fichero, pero los bytes se quedan en RAM.
- **`QPixmap`**: la imagen en el formato que Qt sabe pintar. `loadFromData(bytes, "PNG")` la crea a partir de esos bytes y `QLabel.setPixmap` la muestra.

El objetivo es que el QR, que **contiene la semilla**, nunca se guarde en disco. El comentario del código lo dice: `# in memory only: the key never goes to disk`.

---

## 3. Entendiendo la implementación

### 3.1. Mapa del fichero

`src/ft_otp/gui.py` tiene tres partes:

1. **Líneas 39-91: constantes.** Tamaños, iconos, estilos y **todos los textos** que ve el usuario. Tenerlos juntos permite que los tests comparen con `gui.LOADED` o `gui.NO_KEY_YET` en vez de copiar las frases, y facilita revisar que ningún texto nombre `.env`.
2. **Líneas 94-336: la clase `MainWindow`.** Construye la ventana y contiene un método por cada acción.
3. **Líneas 340-390: funciones del módulo.** `_show_status`, `_user_message`, `run`, `_reset_warning`, `_erase_failure`, `_account`. Son ayudantes que no necesitan `self`.

### 3.2. Cómo se llega a la ventana

`app.py` decide; `gui.py` solo se carga si hace falta:

```python
# src/ft_otp/app.py
def show_gui() -> int:
    """-i: open the graphical interface, which loads the key file itself."""
    # Without a display Qt aborts the whole process instead of raising.
    if not any(
        os.environ.get(name)
        for name in ("DISPLAY", "WAYLAND_DISPLAY", "QT_QPA_PLATFORM")
    ):
        logger.error(NO_DISPLAY)
        return 1
    from ft_otp import gui  # imported here: Qt is only loaded for -i

    return gui.run()
```

Dos defensas:

- **Importación perezosa** (*lazy import*): PySide6 solo se carga con `-i`. Así `-g` y `-k`, la parte obligatoria, funcionan aunque Qt falte o falle (lección 002, §13.1).
- **Comprobación de pantalla**: según el comentario del código, sin pantalla Qt **aborta el proceso entero** en vez de lanzar una excepción, y un `try/except` no lo detendría. Por eso se mira antes si existe `DISPLAY` (X11), `WAYLAND_DISPLAY` (Wayland) o `QT_QPA_PLATFORM` (la variable con la que los tests eligen la plataforma `offscreen`, que funciona sin pantalla).

Después, `gui.run`:

```python
def run() -> int:
    """Show the main window until it is closed; return Qt's exit code."""
    application = QApplication.instance() or QApplication([])
    window = MainWindow()
    window.show()
    return application.exec()
```

`QApplication.instance() or QApplication([])` reutiliza la aplicación si ya existe y la crea si no. Solo puede haber **una** `QApplication` por proceso. En los tests ya la ha creado una *fixture*, y crear otra fallaría. Fíjate en que `run` **devuelve** el código de salida en vez de llamar a `sys.exit`, siguiendo la regla `main(argv) -> int` de la lección 001.

### 3.3. El constructor: montar la ventana

Versión simplificada (ilustración, no es el código real):

```python
class MainWindow(QMainWindow):
    def __init__(self, key_path=None, clock=time.time):
        super().__init__()              # 1. inicializa la parte Qt
        self.seed = None                # 2. estado: la semilla cargada
        self.clock = clock
        # 3. crear widgets y conectar señales
        # 4. colocarlos con layouts
        # 5. arrancar el temporizador de 1 s
        # 6. mensaje inicial de "Generate seed" y cargar ft_otp.key
```

**`super().__init__()`** es obligatorio: ejecuta el constructor de `QMainWindow`, que crea la ventana real en Qt. Sin él, cualquier llamada como `self.setWindowTitle` fallaría.

**El estado de la ventana** son dos atributos:

```python
self.seed: bytes | None = None
self.clock = clock  # tests pass a fake clock
```

`self.seed` es **la fuente de verdad**: si vale `None`, no hay clave cargada, y todo lo demás (código, botón QR) se deduce de ese valor. La semilla solo vive en memoria; nunca se muestra (lo comprueba `test_the_seed_is_never_displayed`).

**La rejilla superior** (`rows`, un `QGridLayout`):

```
columna:   0        1               2                         3
fila 0:   [icono]  "Generate seed"  [hex_path_box........]    [Browse…]
fila 1:                             [hex_status (ocupa columnas 2 y 3)]
fila 2:   [icono]  "Key file"       [key_path_box........]    [Browse…]
fila 3:                             [key_status (ocupa columnas 2 y 3)]
```

Las líneas `rows.addWidget(self.hex_status, 1, 2, 1, 2)` significan: fila 1, columna 2, ocupa 1 fila y 2 columnas. Así el mensaje de estado queda debajo de la caja y del botón juntos.

**El resto, en vertical** (`layout`, un `QVBoxLayout`):

```
rows (la rejilla)
~ muelle ~
otp_label          ← "123456" en 48 puntos
countdown_label    ← "Next code in 18 s"
~ muelle ~
qr_label           ← 340×340 fijo, vacío hasta que se pide
~ muelle ~
bottom_row: [Show QR code] ~ muelle ~ [Reset]
```

Detalle de diseño (comentario en el código): `self.qr_label.setFixedSize(QR_SIZE, QR_SIZE)` reserva el hueco del QR **aunque esté vacío**, para que la ventana no cambie de tamaño al mostrarlo (`# The QR area keeps its room when empty: the window never jumps.`). Además, la ventana entera tiene tamaño fijo (`setFixedSize(*WINDOW_SIZE)`).

**El final del constructor** pone la ventana en marcha:

```python
self.timer = QTimer(self)
self.timer.timeout.connect(self.refresh)
self.timer.start(REFRESH_MS)
_show_status(self.hex_icon, self.hex_status, WAITING_ICON,
             WAITING_STYLE, GENERATE_HINT)
# Read SEED_PATH now, not as a default argument: tests redirect it.
self.load_key(key_path or key_manager.SEED_PATH)
```

El temporizador arranca aquí, pero su primer `timeout` llega cuando ya está funcionando el bucle de eventos. Mientras tanto, `load_key` (que termina llamando a `refresh`) ya ha pintado el primer código.

### 3.4. `_show_status`: un único sitio para pintar el estado

```python
def _show_status(
    icon_label: QLabel, text_label: QLabel, icon: str, style: str, text: str
) -> None:
    icon_label.setText(icon)
    icon_label.setStyleSheet(style)
    text_label.setText(text)
    text_label.setStyleSheet(style)
```

Cada fila tiene un icono y un texto de estado, y hay tres estados posibles, definidos como constantes:

| Estado | Icono | Estilo |
|---|---|---|
| bien | `✓` | `color: green;` |
| fallo | `✗` | `color: red;` |
| en espera / sin cambios | `·` | `color: gray;` |

`setStyleSheet` acepta una mini-sintaxis tipo CSS (las *Qt Style Sheets*). Centralizarlo garantiza que el icono y el texto siempre lleven el mismo color.

### 3.5. `load_key`: cargar una clave (`-k`)

```python
def load_key(self, path: Path) -> None:
    self.key_path_box.setText(str(path))
    try:
        self.seed = key_manager.get_seed(path)
    except KeyManagerError as e:
        self.seed = None
        _show_status(self.key_icon, self.key_status, FAILED_ICON,
                     FAILED_STYLE, _user_message(e))
    else:
        _show_status(self.key_icon, self.key_status, OK_ICON, OK_STYLE,
                     LOADED)
    # A QR code on screen always belongs to the key loaded now.
    self.hide_qr()
    self.qr_button.setEnabled(self.seed is not None)
    self.refresh()
```

Paso a paso:

1. **Escribe la ruta en la caja.** Venga de donde venga (arranque, `Browse…`, Enter), la caja siempre muestra qué fichero se está usando.
2. **Llama al núcleo.** `get_seed` hace todas las comprobaciones (secreto, permisos `0400`, tamaño, base64 exacta, descifrado). La GUI no repite ninguna.
3. **Si falla, `self.seed = None`.** Esto es importante: si antes había otra clave cargada, se olvida. El docstring lo justifica: *"the code shown always belongs to the file named in the box"*. Sin esta línea, la caja mostraría el fichero nuevo (que falló) mientras el código seguiría siendo el de la clave anterior, algo engañoso.
4. **Solo captura `KeyManagerError`.** Los errores previstos se muestran en rojo. Un error de programación (por ejemplo un `TypeError`) no se captura y aparece como traza, igual que en la CLI. Así un *bug* no se disfraza de "fichero inválido".
5. **Pone el resto de la ventana en sintonía con `self.seed`**: oculta el QR (podía ser de la clave anterior), activa o desactiva el botón QR y repinta el código.

`load_from_box` y `browse` solo obtienen una ruta y llaman a `load_key`:

```python
def load_from_box(self) -> None:
    self.load_key(Path(self.key_path_box.text().strip()))

def browse(self) -> None:
    path = self.choose_file("Open a key file", KEY_FILTER)
    if path is not None:
        self.load_key(path)
```

`.strip()` quita espacios accidentales al principio y al final. Y `choose_file` traduce el `""` de "cancelado" a `None`:

```python
def choose_file(self, title: str, file_filter: str) -> Path | None:
    name, _ = QFileDialog.getOpenFileName(
        self, title, str(PROJECT_ROOT), file_filter
    )
    return Path(name) if name else None
```

Esa traducción importa porque `Path("")` es `Path(".")`, la carpeta actual. Si no se filtrara, cancelar el diálogo intentaría cargar un directorio. El filtro `"Key files (*.key);;All files (*)"` usa `;;` para separar las opciones del desplegable de tipos de fichero.

### 3.6. `refresh`: el código y la cuenta atrás

```python
def refresh(self) -> None:
    if self.seed is None:
        self.otp_label.setText(NO_OTP)
        self.countdown_label.setText("")
        return
    now = self.clock()  # one reading: code and countdown always agree
    self.otp_label.setText(totp.totp(self.seed, now))
    self.countdown_label.setText(
        COUNTDOWN.format(seconds=totp.seconds_left(now))
    )
```

Usa dos funciones de `totp.py`:

```python
def totp(key: bytes, unix_time: float) -> str:
    return hotp(key, int(unix_time // TIME_STEP))

def seconds_left(unix_time: float) -> int:
    return TIME_STEP - int(unix_time % TIME_STEP)
```

**Por qué se lee el reloj una sola vez** (`now = self.clock()`): si se leyera dos veces, una para el código y otra para la cuenta atrás, podría ocurrir que la primera lectura cayera en el segundo 29,999 y la segunda en el 30,001. Se vería el código viejo junto a "Next code in 30 s". Con una sola lectura, los dos datos se refieren siempre al mismo instante.

**Por qué refrescar cada segundo** (`REFRESH_MS = 1000`): el código cambia en los segundos :00 y :30, y la cuenta atrás cambia cada segundo. Un temporizador de 30 s se desalinearía de esas fronteras; lo explica la lección 002, §13.3. El comentario de la constante lo resume: el código nuevo aparece como mucho 1 s tarde.

### 3.7. `generate`: guardar una clave nueva (`-g`)

```python
def generate(self, hex_path: Path) -> None:
    self.hex_path_box.setText(str(hex_path))
    try:
        seed = key_manager.read_seed(hex_path)
        replace = False
        if key_manager.stored_key_exists():
            if not self.confirm_replace():
                _show_status(self.hex_icon, self.hex_status, WAITING_ICON,
                             WAITING_STYLE, KEPT)
                return
            replace = True
        key_manager.save_seed(seed, replace=replace)
    except KeyManagerError as e:
        _show_status(self.hex_icon, self.hex_status, FAILED_ICON,
                     FAILED_STYLE, _user_message(e))
        return
    _show_status(self.hex_icon, self.hex_status, OK_ICON, OK_STYLE,
                 STORED.format(path=key_manager.SEED_PATH))
    self.load_key(key_manager.SEED_PATH)
```

Compáralo con `app.store_key`: **es el mismo flujo de tres pasos** (validar → preguntar si ya existe una clave → escribir). Solo cambia la forma de preguntar (un diálogo en vez de `run_menu("key_exists")`) y la de informar (etiquetas en vez de `logger`).

Detalles a fijarse:

- **El orden importa.** Primero se valida el fichero hex y después se pregunta. Si el hex es inválido, no tiene sentido preguntar "¿reemplazar?".
- **Si el usuario dice "No"**, el estado queda gris, no rojo (`KEPT`, "The stored key was kept."). Que el usuario conserve su clave no es un error.
- **Si algo falla, no se llama a `load_key`.** La clave guardada y el código en pantalla quedan como estaban (lo dice el docstring: *"A failure leaves the stored key and the code shown untouched"*).
- **Si va bien, se carga la clave recién guardada**, leyendo y descifrando `ft_otp.key` de nuevo. Así lo que se muestra pasa por el mismo camino que `-k`, en vez de reutilizar la `seed` que se tiene en memoria. Esto último es mi interpretación: confirma de paso que el fichero escrito se puede leer.

`confirm_replace` y `ask` encapsulan el diálogo:

```python
def ask(self, title: str, text: str) -> bool:
    """A Yes/No question; No is the default (Enter does not confirm)."""
    answer = QMessageBox.question(
        self,
        title,
        text,
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    return answer == QMessageBox.StandardButton.Yes
```

- `Yes | No`: los botones se combinan con `|` porque son *flags* (bits que se pueden sumar).
- El quinto argumento es el **botón por defecto**, el que se activa al pulsar Enter. Es `No`: una acción destructiva nunca se confirma con un Enter despistado. Es el equivalente a la regla de los menús curses de poner la opción segura primero (`CLAUDE.md`: *"safe option first"*).
- Que `ask` devuelva un `bool` aísla a los demás métodos de Qt: `reset_clicked` solo ve `True` o `False`. Gracias a eso, los tests pueden sustituir `ask` por una función que contesta sola (§3.10).

### 3.8. `reset_clicked`: borrar todo (`--reset`)

```python
def reset_clicked(self) -> None:
    status = key_manager.reset_status()
    if all(kind is PathKind.ABSENT for kind in status.values()):
        self.inform(RESET_TITLE, RESET_NOTHING)
        return
    if not (
        self.ask(RESET_TITLE, _reset_warning(status))
        and self.ask(RESET_TITLE, RESET_CONFIRM)
    ):
        self.inform(RESET_TITLE, RESET_CANCELLED)
        return
    failures = [
        _erase_failure(result)
        for result in key_manager.reset()
        if result.outcome is ResetOutcome.NOT_ERASED
    ]
    # The window shows what is on disk now: no key, nothing generated.
    _show_status(self.hex_icon, self.hex_status, WAITING_ICON,
                 WAITING_STYLE, GENERATE_HINT)
    self.hex_path_box.clear()
    self.load_key(key_manager.SEED_PATH)
    if failures:
        text = "\n".join([RESET_FAILED, *(f"- {f}" for f in failures)])
        self.inform(RESET_TITLE, text, failed=True)
    else:
        self.inform(RESET_TITLE, RESET_DONE)
```

Es la misma estructura que `app.reset`:

1. **¿Hay algo que borrar?** Si no, se informa y se termina sin preguntar nada.
2. **Dos confirmaciones.** El `and` hace **evaluación en cortocircuito** (*short-circuit*): si el primer `ask` devuelve `False`, el segundo ni se muestra. El test `test_reset_cancelled_at_either_question` comprueba que el flujo se detiene en el primer "No".
3. **Borrar y quedarse con los fallos.** `key_manager.reset()` devuelve un `ResetResult` por fichero; la *list comprehension* se queda con los `NOT_ERASED` y los convierte en texto.
4. **Repintar según lo que hay en disco.** En vez de poner `self.seed = None` a mano, vuelve a llamar a `load_key(SEED_PATH)`. Como el fichero ya no existe, `load_key` muestra el fallo, borra la semilla, oculta el QR y desactiva su botón. Es **una sola fuente de verdad**: la ventana se sincroniza con el disco, no con lo que el código "cree" que pasó. Por ejemplo, si el borrado falló, la clave sigue cargándose.
5. **Informar del resultado**, con un diálogo de aviso si algo falló.

### 3.9. No nombrar nunca el secreto

Hay una decisión del usuario registrada en `MEMORY.md` (2026-12-06): *el usuario de la GUI nunca ve `.env`*. Solo maneja el fichero hex y el fichero de clave, y el secreto es un detalle interno. Pero los mensajes de `SecretError` del núcleo sí nombran la ruta (por ejemplo `SECRET_MISSING` en `secret.py`). Tres funciones hacen la traducción:

```python
def _user_message(error: KeyManagerError) -> str:
    if not isinstance(error, SecretError):
        return str(error)
    if not os.path.lexists(secret.ENV_PATH):
        return NO_KEY_YET
    return SECRET_UNUSABLE
```

- Un error que no viene del secreto (fichero inexistente, permisos, hex inválido) se muestra tal cual.
- Si el secreto **no existe**, para el usuario significa "aún no has generado ninguna clave" (`NO_KEY_YET`). Es cierto: `.env` solo se crea al guardar la primera clave.
- Si el secreto **existe pero no sirve**, la única salida es hacer un reset (`SECRET_UNUSABLE`).

`os.path.lexists` (y no `exists`) devuelve `True` también para un enlace simbólico roto. Así un `.env` convertido en enlace roto cuenta como "existe pero no sirve", no como "no hay clave".

`_reset_warning` y `_erase_failure` aplican el mismo criterio a los textos del reset: en vez de la ruta de `.env` dicen *"the program's internal secret"*. El test `test_no_window_text_names_the_secret_or_the_seed` lo vigila.

### 3.10. El QR

```python
def qr_clicked(self) -> None:
    if self.qr_label.pixmap().isNull():
        self.show_qr()
    else:
        self.hide_qr()
```

El botón alterna entre mostrar y ocultar. El estado "¿se ve el QR?" no se guarda en una variable aparte: se **pregunta al propio widget** (`pixmap().isNull()`, es decir, "¿la etiqueta no tiene imagen?"). Así no hay dos datos que puedan contradecirse.

```python
def show_qr(self) -> None:
    if self.seed is None:
        return
    uri = totp.provisioning_uri(self.seed, _account())
    qr = segno.make(uri, error=QR_ERROR)
    # A whole number of pixels per module keeps the code sharp.
    width, _ = qr.symbol_size(scale=1, border=QR_BORDER)
    buffer = io.BytesIO()  # in memory only: the key never goes to disk
    qr.save(buffer, kind="png", scale=max(1, QR_SIZE // width),
            border=QR_BORDER)
    pixmap = QPixmap()
    pixmap.loadFromData(buffer.getvalue(), "PNG")
    self.qr_label.setPixmap(pixmap)
    self.qr_button.setText(HIDE_QR)
```

1. **El URI**: `totp.provisioning_uri` construye el enlace `otpauth://totp/ft_otp:<cuenta>?secret=<base32>&issuer=ft_otp&algorithm=SHA1&digits=6&period=30`. Los parámetros coinciden con los de `totp.py`, para que la app del móvil calcule los mismos códigos. La cuenta es tu login (`getpass.getuser()`), y si no se puede obtener, `"user"` (`_account`).
2. **El símbolo QR**: `segno.make(uri, error="m")`. El nivel de corrección de errores M permite leer el código aunque esté parcialmente dañado; el comentario indica que es el que usan las apps autenticadoras.
3. **El tamaño nítido.** Un QR está hecho de cuadraditos llamados **módulos**. Si a cada módulo le tocaran, por ejemplo, 2,5 píxeles, los bordes saldrían borrosos o desiguales. Por eso se mide primero el símbolo con `scale=1` (un píxel por módulo, más 4 módulos de margen, la "zona tranquila" o *quiet zone* que exige el estándar). Después se calcula cuántos píxeles **enteros** caben por módulo en 340 px: `QR_SIZE // width`. `max(1, …)` evita una escala 0 si el símbolo fuera más ancho que 340.
4. **Memoria → imagen**: PNG en un `BytesIO` → `QPixmap` → etiqueta.

`hide_qr` vacía la etiqueta. Se llama desde `load_key`, así que cargar otra clave, generar una o hacer un reset siempre quita un QR que ya no corresponde.

### 3.11. Cómo se prueba una ventana (`tests/test_gui.py`)

Probar una GUI tiene tres problemas, y cada uno tiene su solución en el fichero de tests:

| Problema | Solución en `tests/test_gui.py` |
|---|---|
| No hay pantalla (CI, terminal remota) | `os.environ["QT_QPA_PLATFORM"] = "offscreen"` **antes** de importar Qt: Qt dibuja en memoria |
| Un diálogo real espera un clic **para siempre** y cuelga la suite | *fixture* `no_real_dialogs` (autouse): sustituye `QMessageBox.question/information/warning` y `QFileDialog.getOpenFileName` por una función que hace fallar el test |
| La hora cambia en cada ejecución | `FakeClock`, inyectado en `MainWindow(key_path, clock)` |

Para los flujos con preguntas, la clase `Dialogs` sustituye los métodos `ask` e `inform` **de la ventana** por versiones que contestan una lista de respuestas preparada y apuntan lo que se mostró. Aquí se ve la ventaja de haber aislado Qt en `ask`/`inform`: el test cambia dos métodos en lugar de pelearse con Qt.

Otro detalle que recoge `MEMORY.md`: crear la `QApplication` cambia el *locale* del proceso, lo que traduciría los mensajes de error del sistema en otros tests. La *fixture* `application` lo guarda y lo restaura.

He ejecutado `.venv/bin/python -m pytest -q tests/test_gui.py tests/test_totp.py`: **92 passed**.

---

## 4. Flujo de ejecución

### 4.1. Arranque y refresco

```mermaid
sequenceDiagram
    participant U as Usuario
    participant A as app.py
    participant G as gui.run / MainWindow
    participant K as key_manager
    participant T as totp
    participant Q as Bucle de Qt

    U->>A: ./ft_otp -i
    A->>A: show_gui(): ¿DISPLAY / WAYLAND_DISPLAY / QT_QPA_PLATFORM?
    A->>G: import gui; gui.run()
    G->>G: MainWindow(): widgets, layouts, señales, QTimer.start(1000)
    G->>K: load_key(SEED_PATH) → get_seed(path)
    alt clave válida
        K-->>G: seed (bytes)
        G->>G: ✓ "Key loaded.", botón QR activo
    else KeyManagerError
        K-->>G: excepción
        G->>G: seed = None, ✗ _user_message(e)
    end
    G->>T: refresh(): totp(seed, now), seconds_left(now)
    G->>Q: window.show(); application.exec()
    loop cada 1000 ms
        Q->>G: timer.timeout → refresh()
        G->>T: totp / seconds_left con una sola lectura del reloj
    end
    U->>Q: cierra la ventana
    Q-->>A: exec() devuelve el código de salida
```

### 4.2. Qué hace cada botón

```mermaid
flowchart TD
    GB["Generate seed: Browse… o Enter"] --> GEN[generate]
    GEN --> RS[key_manager.read_seed]
    RS -->|error| RED1["✗ en la fila hex"]
    RS --> EX{stored_key_exists?}
    EX -->|sí| ASK1{"ask: ¿reemplazar? (No por defecto)"}
    ASK1 -->|No| GRAY["· The stored key was kept."]
    ASK1 -->|Sí| SAVE[save_seed replace=True]
    EX -->|no| SAVE2[save_seed]
    SAVE --> LK
    SAVE2 --> LK
    KB["Key file: Browse… o Enter"] --> LK[load_key]
    RB[Reset] --> RST[reset_clicked]
    RST --> ST{reset_status: ¿todo ABSENT?}
    ST -->|sí| NOTH[inform: Nothing to reset]
    ST -->|no| ASK2{"ask x2"}
    ASK2 -->|algún No| CANC[inform: cancelled]
    ASK2 -->|Sí y Sí| ERASE[key_manager.reset]
    ERASE --> LK
    LK --> GS[key_manager.get_seed]
    GS --> SYNC["seed actualizado, hide_qr, botón QR, refresh"]
    QB[Show/Hide QR code] --> QRC{¿pixmap vacío?}
    QRC -->|sí| SHOW[show_qr: URI → segno → BytesIO → QPixmap]
    QRC -->|no| HIDE[hide_qr]
```

Observa que **todos los caminos que cambian la clave terminan en `load_key`**. Es el punto único donde la ventana se pone al día.

---

## 5. Decisiones técnicas importantes

- **La ventana llama al núcleo directamente y guarda la semilla.** `MEMORY.md` registra esta decisión ("option A", aprobada por el usuario): la GUI necesita la semilla para el QR y debe seguir los cambios de clave hechos desde la propia ventana. Una función preparada en `app.py` y pasada a la GUI no podría seguir esos cambios. Desventaja: `gui.py` repite la estructura de `store_key` y `reset` de `app.py`. Si cambias una regla del flujo (por ejemplo, el orden "validar → preguntar → escribir"), **cámbiala en los dos sitios**.
- **Temporizador de 1 s, no de 30 s.** Evita desalinearse con las fronteras :00/:30 y alimenta la cuenta atrás (también está en `MEMORY.md`).
- **"No" por defecto en todas las preguntas.** Las acciones destructivas necesitan un clic explícito.
- **El usuario nunca ve `.env`.** Decisión del usuario; para hacerla posible, `secret.load_secret` lanza `SecretError` ante cualquier problema con `.env`, y la GUI traduce ese error con `_user_message`.
- **Estado único (`self.seed`) y resincronización con el disco.** Mi interpretación: es lo que hace que nunca se vea un código de una clave distinta de la que indica la caja, y la batería de tests lo comprueba en varios puntos (`test_a_failed_load_clears_the_previous_code`, `test_reset_hides_the_qr`…).
- **Solo `PySide6_Essentials`.** El metapaquete `PySide6` arrastra módulos que pesan cientos de MB (`MEMORY.md`), y para widgets basta con Essentials.

**Al modificar el código, vigila:**

- No cambies `key_path=None` por `key_path=key_manager.SEED_PATH` en la firma (§2.7). Los tests empezarían a usar el `ft_otp.key` real.
- Cualquier diálogo nuevo debe pasar por `ask`/`inform` (o sustituirse en los tests). Si no, `no_real_dialogs` hará fallar el test, y menos mal: sin esa *fixture*, la suite se colgaría.
- Cualquier texto nuevo que el usuario vaya a ver: revisa que no contenga la semilla ni la ruta del secreto.

---

## 6. Ejemplos prácticos

**La cuenta atrás con valores concretos.** `STEP_START = 1234567860.0` es múltiplo de 30 (es una frontera). Valores calculados con `totp.seconds_left`:

| `now` | `int(now // 30)` (contador) | `seconds_left(now)` | Texto |
|---|---|---|---|
| `STEP_START + 0` | 41152262 | 30 | `Next code in 30 s` |
| `STEP_START + 12.4` | 41152262 | 18 | `Next code in 18 s` |
| `STEP_START + 29.9` | 41152262 | 1 | `Next code in 1 s` |
| `STEP_START + 30` | 41152263 | 30 | código nuevo |

Así nunca se muestra "0 s": se va de 1 a 30 porque cambia el código. `test_countdown_and_code_follow_the_clock` hace exactamente esta traza moviendo el `FakeClock`.

**El tamaño del QR** (calculado con `segno` en el `.venv`, cuenta `druke`):

| Semilla | Longitud del URI | Ancho del símbolo con margen | Escala `340 // ancho` | Imagen final |
|---|---|---|---|---|
| 32 bytes (64 hex, el mínimo) | 135 caracteres | 57 módulos | 5 px/módulo | 285×285 px |
| 512 bytes (1024 hex, el máximo) | 903 caracteres | 121 módulos | 2 px/módulo | 242×242 px |

Curiosidad: el QR de la clave más larga sale **más pequeño** en pantalla, porque tiene más módulos y a cada uno le tocan menos píxeles enteros. Por eso `test_qr_fits_its_area_and_stays_sharp` comprueba los dos extremos.

**Un URI real** (semilla `bytes(range(32))`, cuenta `alice`):

```
otpauth://totp/ft_otp:alice?secret=AAAQEAYEAUDAOCAJBIFQYDIOB4IBCEQTCQKRMFYYDENBWHA5DYPQ&issuer=ft_otp&algorithm=SHA1&digits=6&period=30
```

**Qué ve el usuario en cada situación de carga** (rama de `_user_message`):

| Situación | Texto en la fila "Key file" |
|---|---|
| Todo bien | `✓ Key loaded.` |
| Primera vez, nunca se generó una clave (no hay `.env`) | `✗ No key has been generated yet: choose a hex file in Generate seed.` |
| `.env` existe pero no sirve | `✗ The program's internal secret is unusable. Run ft_otp --reset, then generate the key again.` |
| `ft_otp.key` con permisos `0644` | el mensaje de `get_seed`, que contiene "must be read-only for its owner" |

---

## 7. ¿Qué debo recordar?

- **Una GUI no sigue una receta, reacciona a eventos.** El constructor prepara la ventana y conecta señales; `application.exec()` cede el control a Qt, que llama a tus métodos cuando algo ocurre.
- **`gui.py` es solo presentación.** Toda la validación y la criptografía están en `key_manager`, `secret` y `totp`. Si un comportamiento de clave te parece incorrecto en la GUI, búscalo en el núcleo.
- **`self.seed` es el único estado, y `load_key` es el punto de sincronización.** Generar, cargar y hacer un reset terminan ahí; ese método actualiza semilla, mensaje, QR, botón y código de una vez.
- **`refresh` lee el reloj una sola vez** y recibe el reloj por inyección; eso hace que los tests sean deterministas.
- **Los diálogos pasan por `ask` e `inform`**, con "No" por defecto, y los tests los sustituyen porque uno real colgaría la suite.
- **La semilla nunca se muestra como texto ni se escribe en disco**; solo sale codificada en el QR, en memoria, cuando el usuario lo pide.

---

## 8. Para seguir aprendiendo

- Qt for Python, [señales y slots](https://doc.qt.io/qtforpython-6/tutorials/basictutorial/signals_and_slots.html) y [la documentación de `QMessageBox`](https://doc.qt.io/qtforpython-6/PySide6/QtWidgets/QMessageBox.html) (botones estándar y botón por defecto).
- Qt, [Layout Management](https://doc.qt.io/qt-6/layout.html): cómo reparten el espacio los layouts y los *stretch*.
- `segno`, [documentación](https://segno.readthedocs.io/): `make`, `symbol_size`, `save` con `scale` y `border`.
- Python, [valores por defecto de los parámetros](https://docs.python.org/3/reference/compound_stmts.html#function-definitions) (busca "Default parameter values are evaluated from left to right when the function definition is executed").
- Pendiente en este curso: `totp.py` no tiene todavía una lección propia sobre el código real (la 002 explica la teoría). Merece un `/lesson src/ft_otp/totp.py`.

---

## Limitaciones y puntos sin verificar

- **No he abierto la ventana en una pantalla real.** El comportamiento visual (colocación, colores, aspecto del QR) se deduce del código y de los tests en modo `offscreen`. Que el QR se escanee bien con una app real lo registra `MEMORY.md` como comprobado una vez con `zxing-cpp`; yo no lo he repetido.
- **Que Qt aborte el proceso sin pantalla** está tomado del comentario de `app.show_gui`; no lo he reproducido.
- **El QR muestra la semilla**, aunque codificada. El docstring de `gui.py` dice que la semilla nunca se muestra, y es cierto como texto, pero cualquiera que fotografíe o capture la pantalla con el QR visible puede importar la clave. Es inherente a la función (por eso el QR está oculto hasta que se pide); conviene tenerlo presente.
- **Detalles de forma observados (sin efecto en el comportamiento):** la línea 6 del docstring del módulo supera el ancho de línea habitual, y `import segno` está entre dos importaciones de PySide6 en vez de agrupado aparte. No los he cambiado: no es tarea de esta documentación.
- **La lógica de flujo está duplicada** entre `app.py` y `gui.py` (ver §5). No es un error, pero es un punto de mantenimiento.
