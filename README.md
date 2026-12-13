# practica2_vision

Paquete de ROS 2 Jazzy para la **Práctica 2: ingesta, calibración y procesamiento de imágenes**.

Esta guía explica qué hace el paquete, dónde está cada requisito y cómo ejecutarlo paso a paso
dentro del entorno Docker de la asignatura.

## Resumen: dónde se cumple cada requisito

| # | Requisito | Implementación | Cómo se ejecuta |
|---|-----------|----------------|-----------------|
| 1 | Publicador de imágenes con `usb_cam` | [`launch/camera.launch.py`](launch/camera.launch.py) + [`config/usb_cam_params.yaml`](config/usb_cam_params.yaml) | `ros2 launch practica2_vision camera.launch.py` |
| 2 | Suscriptor que ingiere 10 imágenes diferentes entre sí y las almacena | [`practica2_vision/image_collector_node.py`](practica2_vision/image_collector_node.py) (clase `ImageCollectorNode`) | `ros2 run practica2_vision image_collector` |
| 3 | Calibración con `camera_calibration` | Resultado en [`config/camera_calibration.yaml`](config/camera_calibration.yaml) | `ros2 run camera_calibration cameracalibrator ...` (ver [paso 3](#3-calibración-de-la-cámara-camera_calibration)) |
| 4 | Aplicar la calibración con OpenCV usando `cv_bridge` | [`practica2_vision/image_rectifier_node.py`](practica2_vision/image_rectifier_node.py) (clases `CameraCalibration` e `ImageRectifierNode`) | `ros2 run practica2_vision image_rectifier` |

Flujo de datos:

```
                       /image_raw ──► image_collector ──► 10 PNG distintas en disco
usb_cam (launch) ──►   /image_raw ──► image_rectifier ──► /image_rectified (imagen corregida)
                       /camera_info (K y D de config/camera_calibration.yaml)
```

## Estructura del paquete

```
practica2_vision/
├── config/
│   ├── usb_cam_params.yaml          # Parámetros de usb_cam (dispositivo, resolución, formato...)
│   └── camera_calibration.yaml      # Calibración obtenida con camera_calibration
├── launch/
│   └── camera.launch.py             # Arranca el publicador usb_cam con su configuración
├── practica2_vision/
│   ├── image_collector_node.py      # Requisito 2: suscriptor que guarda 10 imágenes distintas
│   └── image_rectifier_node.py      # Requisito 4: corrige la distorsión con OpenCV
├── test/                            # Tests de estilo de ROS 2 (flake8, pep257, copyright)
├── package.xml
└── setup.py
```

## 0. Preparación

### Requisitos

- Entorno Docker de la asignatura con ROS 2 Jazzy (incluye `usb_cam`, `camera_calibration`,
  `cv_bridge` y OpenCV).
- Una cámara USB accesible como `/dev/video0` dentro del contenedor.

### Cámara de un portátil con Windows (WSL 2)

> Si la cámara ya aparece como `/dev/video0` dentro del contenedor, este apartado se puede saltar.

Docker Desktop no ve la webcam de Windows directamente. Hay que compartirla con WSL mediante
[usbipd-win](https://github.com/dorssel/usbipd-win):

```powershell
# PowerShell como administrador
winget install --exact dorssel.usbipd-win
usbipd list                          # localizar el BUSID de la cámara
usbipd bind --busid <BUSID>          # sólo la primera vez
usbipd attach --wsl --busid <BUSID>  # tras cada reinicio del equipo
```

Después hay que dar acceso al dispositivo al contenedor creando un
`docker-compose.override.yml` junto al `docker-compose.yml` del entorno y reiniciándolo:

```yaml
services:
  desktop:
    devices:
      - /dev/video0:/dev/video0
      - /dev/video1:/dev/video1
    group_add:
      - video
```

A través de USB/IP el vídeo sin comprimir (YUYV) llega corrupto. Por eso
[`config/usb_cam_params.yaml`](config/usb_cam_params.yaml) usa `pixel_format: mjpeg2rgb`, que
pide a la cámara JPEG y `usb_cam` lo descomprime a RGB.

### Compilación

Todos los comandos de esta guía se ejecutan **en terminales dentro del contenedor**
(escritorio noVNC o `docker exec`). En cada terminal nueva hay que cargar el entorno:

```bash
cd ~/ros_workspace
colcon build --packages-select practica2_vision
source install/setup.bash
```

## 1. Publicador de imágenes (`usb_cam`)

```bash
ros2 launch practica2_vision camera.launch.py
```

El launch arranca el nodo `usb_cam` con los parámetros de
[`config/usb_cam_params.yaml`](config/usb_cam_params.yaml):

| Parámetro         | Valor                                                   | Motivo |
|-------------------|---------------------------------------------------------|--------|
| `video_device`    | `/dev/video0`                                           | Cámara del equipo. |
| `pixel_format`    | `mjpeg2rgb`                                             | Imagen correcta a través de USB/IP (ver arriba). |
| `image_width/height` | `640` x `480`                                        | Misma resolución con la que se calibró. |
| `framerate`       | `15.0`                                                  | Suficiente para la práctica y ligero para el contenedor. |
| `camera_name`     | `webcam`                                                | Debe coincidir con el nombre guardado en la calibración. |
| `camera_info_url` | `package://practica2_vision/config/camera_calibration.yaml` | `usb_cam` publica la calibración en `/camera_info`. |

Se publica:

- `/image_raw`: imágenes de la cámara (`sensor_msgs/Image`).
- `/camera_info`: parámetros de calibración (`sensor_msgs/CameraInfo`).

Para **ver las imágenes** (en otra terminal):

```bash
ros2 run rqt_image_view rqt_image_view /image_raw
```

Se puede usar otro archivo de parámetros sin tocar el paquete:

```bash
ros2 launch practica2_vision camera.launch.py params_file:=/ruta/a/mis_parametros.yaml
```

## 2. Suscriptor e ingesta de 10 imágenes distintas (`image_collector`)

Con el publicador en marcha, en otra terminal:

```bash
ros2 run practica2_vision image_collector
```

Mientras se ejecuta, hay que mover la cámara o algo delante de ella: el nodo sólo guarda
imágenes que cambian. Al llegar a 10 termina solo.

Las imágenes se guardan como `image_01.png` … `image_10.png` en
`~/ros_workspace/captured_images`.

**Cómo garantiza que sean diferentes entre sí:**

1. Convierte cada mensaje a OpenCV con `cv_bridge` (`imgmsg_to_cv2`, codificación `bgr8`).
2. La pasa a escala de grises y calcula la **diferencia media absoluta por píxel**
   (`cv2.absdiff`) con **cada una** de las imágenes ya guardadas.
3. Sólo la guarda si supera el umbral (`min_mean_difference`, 10 sobre 255) frente a
   **todas** ellas. Así no se repite ninguna, ni siquiera si la escena vuelve a su estado
   inicial (comparar sólo con la última no lo garantizaría).

Parámetros configurables:

| Parámetro             | Tipo   | Valor por defecto                 | Descripción |
|-----------------------|--------|-----------------------------------|-------------|
| `image_topic`         | string | `/image_raw`                      | Topic del que se reciben las imágenes. |
| `output_directory`    | string | `~/ros_workspace/captured_images` | Carpeta donde se guardan las imágenes. |
| `images_to_capture`   | int    | `10`                              | Número de imágenes a almacenar. |
| `min_mean_difference` | double | `10.0`                            | Diferencia media mínima por píxel (0-255) frente a cada imagen guardada. |

Ejemplo cambiando parámetros:

```bash
ros2 run practica2_vision image_collector --ros-args -p images_to_capture:=5 -p min_mean_difference:=15.0
```

### Probar el suscriptor sin cámara

- **Imágenes en movimiento** (debe guardar 10 y terminar):
  ```bash
  ros2 run image_tools cam2image --ros-args -p burger_mode:=true -r image:=/image_raw
  ```
- **Imagen siempre idéntica** (debe guardar sólo 1 y quedarse esperando):
  ```bash
  ros2 topic pub -r 10 /image_raw sensor_msgs/msg/Image "{height: 2, width: 2, encoding: bgr8, step: 6, data: [0,0,0,0,0,0,0,0,0,0,0,0]}"
  ```

## 3. Calibración de la cámara (`camera_calibration`)

La calibración ya está hecha y guardada en
[`config/camera_calibration.yaml`](config/camera_calibration.yaml). Estos son los pasos que se
siguieron, por si se quiere repetir.

1. Con el publicador en marcha (paso 1), lanzar el calibrador:

   ```bash
   ros2 run camera_calibration cameracalibrator \
     --size 9x6 --square 0.006 --no-service-check \
     --ros-args -r image:=/image_raw
   ```

   - `--size 9x6`: esquinas **interiores** del tablero de ajedrez (10x7 casillas).
   - `--square 0.006`: lado de cada casilla en metros (6 mm). Sólo afecta a la escala de la
     posición del tablero, no a los parámetros intrínsecos.
   - `--no-service-check`: no esperar al servicio `set_camera_info` (el YAML se instala con el
     paquete en lugar de que `usb_cam` lo escriba).

2. Mover el tablero por toda la imagen (cerca, lejos, inclinado, en las esquinas) hasta que
   las barras **X, Y, Size y Skew** se pongan en verde y se active **CALIBRATE**. Se usaron
   45 imágenes.
3. Pulsar **CALIBRATE** y luego **SAVE**. Se genera `/tmp/calibrationdata.tar.gz`.
4. Extraer `ost.yaml` y copiarlo al paquete con el nombre esperado:

   ```bash
   mkdir -p /tmp/calib && tar -xzf /tmp/calibrationdata.tar.gz -C /tmp/calib
   cp /tmp/calib/ost.yaml ~/ros_workspace/src/practica2_vision/config/camera_calibration.yaml
   ```

5. Recompilar el paquete para que se instale el nuevo YAML.

**Resultado** (cámara HP TrueVision HD, 640x480):

| Parámetro | Valor |
|-----------|-------|
| Distancias focales `fx`, `fy` | 670.65, 674.82 px |
| Centro óptico `cx`, `cy` | 326.39, 220.15 px |
| Distorsión `k1, k2, p1, p2, k3` (modelo `plumb_bob`) | -0.1847, 0.2277, 0.0046, 0.0019, 0.0 |

**Comprobar que se usa la calibración:** con el publicador en marcha,

```bash
ros2 topic echo --once /camera_info
```

debe mostrar estos valores en los campos `k` y `d`.

## 4. Aplicación de la calibración con OpenCV (`image_rectifier`)

Con el publicador en marcha, en otra terminal:

```bash
ros2 run practica2_vision image_rectifier
```

Y para comparar la imagen original con la corregida, abrir dos visores:

```bash
ros2 run rqt_image_view rqt_image_view /image_raw
ros2 run rqt_image_view rqt_image_view /image_rectified
```

En la imagen corregida las líneas rectas (marcos de puertas, bordes de la mesa) que en la
original aparecen curvadas cerca de los bordes vuelven a verse rectas.

**Cómo funciona:**

1. **Al arrancar** (una sola vez):
   - `CameraCalibration.from_yaml` lee la matriz `K` y los coeficientes `D` del YAML.
   - `cv2.getOptimalNewCameraMatrix` calcula la matriz de la imagen corregida (con `alpha`
     se elige entre recortar los bordes negros o conservar todos los píxeles).
   - `cv2.initUndistortRectifyMap` precalcula, para cada píxel corregido, de qué píxel de la
     imagen original sale. Como la calibración no cambia, no hace falta recalcularlo en
     cada imagen.
2. **Por cada imagen recibida:**
   - `cv_bridge.imgmsg_to_cv2`: `sensor_msgs/Image` → imagen de OpenCV.
   - `cv2.remap`: aplica los mapas precalculados (corrección de la distorsión).
   - `cv_bridge.cv2_to_imgmsg`: imagen de OpenCV → `sensor_msgs/Image`, conservando la
     cabecera (marca de tiempo y `frame_id`) de la original.
   - Se publica en `/image_rectified`.

Parámetros configurables:

| Parámetro          | Tipo   | Valor por defecto                         | Descripción |
|--------------------|--------|-------------------------------------------|-------------|
| `calibration_file` | string | `config/camera_calibration.yaml` instalado | YAML de calibración. |
| `input_topic`      | string | `/image_raw`                              | Imágenes originales. |
| `output_topic`     | string | `/image_rectified`                        | Imágenes corregidas. |
| `alpha`            | double | `0.0`                                     | 0 recorta los bordes negros; 1 conserva todos los píxeles. |

Ejemplo conservando toda la imagen original:

```bash
ros2 run practica2_vision image_rectifier --ros-args -p alpha:=1.0
```

## Demostración completa

Cuatro terminales dentro del contenedor (en cada una, `cd ~/ros_workspace && source install/setup.bash`):

| Terminal | Comando |
|----------|---------|
| 1 | `ros2 launch practica2_vision camera.launch.py` |
| 2 | `ros2 run practica2_vision image_rectifier` |
| 3 | `ros2 run rqt_image_view rqt_image_view /image_rectified` |
| 4 | `ros2 run practica2_vision image_collector` (mover la cámara hasta que guarde 10) |

Con `ros2 run rqt_graph rqt_graph` se ve el grafo: `/usb_cam` publica `/image_raw`, al que
están suscritos `/image_collector` y `/image_rectifier`, y este publica `/image_rectified`.

## Calidad del código y tests

- Programación orientada a objetos: `ImageCollectorNode`, `CameraCalibration` (dataclass
  inmutable) e `ImageRectifierNode`.
- Docstrings en formato NumPy en módulos, clases y funciones; comentarios que explican el
  *porqué* de cada decisión.
- Type hints en parámetros, retornos y atributos.
- Nomenclatura PEP-8, métodos internos con `_` delante y constantes con nombre en lugar de
  valores mágicos.
- Pasa los tests de estilo de ROS 2 (flake8 y pep257):

```bash
cd ~/ros_workspace
colcon test --packages-select practica2_vision
colcon test-result --verbose
```

## Problemas habituales

| Síntoma | Solución |
|---------|----------|
| `usb_cam` no arranca o no encuentra `/dev/video0` | Volver a ejecutar `usbipd attach --wsl --busid <BUSID>` y reiniciar el contenedor. |
| Imagen verde, rayada o cortada | Usar `pixel_format: mjpeg2rgb` (es el valor por defecto del YAML del paquete). |
| `image_rectifier` ignora las imágenes | La resolución de la cámara debe ser la calibrada (640x480). |
| `ros2 topic hz/echo` falla con *context is invalid* | `ros2 daemon stop` y repetir el comando. |
