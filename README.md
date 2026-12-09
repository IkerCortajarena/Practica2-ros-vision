# practica2_vision

Paquete de ROS 2 Jazzy para la **Práctica 2: ingesta, calibración y procesamiento de imágenes**.

El paquete permite:

1. Publicar las imágenes de una cámara USB mediante el paquete `usb_cam`.
2. Ingerir y almacenar 10 imágenes **distintas entre sí** con un nodo suscriptor.
3. Calibrar la cámara con el paquete `camera_calibration`.
4. Aplicar la calibración a la imagen de la cámara con OpenCV, convirtiendo los mensajes con `cv_bridge`.

## Estructura del paquete

```
practica2_vision/
├── practica2_vision/
│   └── image_collector_node.py   # Suscriptor que guarda 10 imágenes distintas
├── test/                         # Tests de estilo de ROS 2 (flake8, pep257, copyright)
├── package.xml
└── setup.py
```

## Requisitos

- Entorno Docker de la asignatura con ROS 2 Jazzy (incluye `usb_cam`, `cv_bridge` y OpenCV).
- Una cámara USB accesible como `/dev/video0` dentro del contenedor.

### Usar la webcam de un portátil con Windows (WSL 2)

Docker Desktop no ve la webcam de Windows directamente. Hay que compartirla con WSL mediante
[usbipd-win](https://github.com/dorssel/usbipd-win):

```powershell
# PowerShell como administrador
winget install --exact dorssel.usbipd-win
usbipd list                          # localizar el BUSID de la cámara
usbipd bind --busid <BUSID>          # sólo la primera vez
usbipd attach --wsl --busid <BUSID>  # tras cada reinicio del equipo
```

Después hay que añadir el dispositivo al contenedor creando un `docker-compose.override.yml`
junto al `docker-compose.yml` del entorno:

```yaml
services:
  desktop:
    devices:
      - /dev/video0:/dev/video0
      - /dev/video1:/dev/video1
    group_add:
      - video
```

A través de USB/IP el vídeo sin comprimir llega corrupto, por lo que hay que lanzar `usb_cam`
con `pixel_format:=mjpeg2rgb`.

## Compilación

Dentro del contenedor:

```bash
cd ~/ros_workspace
colcon build --packages-select practica2_vision
source install/setup.bash
```

## Uso

### 1. Publicador de imágenes (`usb_cam`)

```bash
ros2 run usb_cam usb_cam_node_exe --ros-args -p pixel_format:=mjpeg2rgb -p framerate:=15.0
```

Las imágenes se publican en el topic `/image_raw`. Se pueden visualizar con:

```bash
ros2 run rqt_image_view rqt_image_view
```

<!-- TODO (Erlantz): documentar aquí el launch file del publicador y su archivo de configuración. -->

### 2. Suscriptor e ingesta de imágenes (`image_collector`)

```bash
ros2 run practica2_vision image_collector
```

El nodo se suscribe a `/image_raw`, convierte cada mensaje a una imagen de OpenCV con
`cv_bridge` y la guarda sólo si su diferencia media en escala de grises respecto a la última
imagen guardada supera un umbral. Así se descartan los fotogramas repetidos de una escena
estática. Al guardar 10 imágenes el nodo termina por sí solo.

Las imágenes se guardan como `image_01.png` … `image_10.png` en
`~/ros_workspace/captured_images`.

Parámetros configurables:

| Parámetro             | Tipo   | Valor por defecto                 | Descripción                                                        |
|-----------------------|--------|-----------------------------------|--------------------------------------------------------------------|
| `image_topic`         | string | `/image_raw`                      | Topic del que se reciben las imágenes.                             |
| `output_directory`    | string | `~/ros_workspace/captured_images` | Carpeta donde se guardan las imágenes.                             |
| `images_to_capture`   | int    | `10`                              | Número de imágenes a almacenar.                                    |
| `min_mean_difference` | double | `10.0`                            | Diferencia media mínima por píxel (0-255) para considerar una imagen distinta. |

Ejemplo cambiando parámetros:

```bash
ros2 run practica2_vision image_collector --ros-args -p images_to_capture:=5 -p min_mean_difference:=15.0
```

#### Probar el suscriptor sin cámara

- **Imágenes en movimiento** (debe guardar 10 y terminar):
  ```bash
  ros2 run image_tools cam2image --ros-args -p burger_mode:=true -r image:=/image_raw
  ```
- **Imagen siempre idéntica** (debe guardar sólo 1 y quedarse esperando):
  ```bash
  ros2 topic pub -r 10 /image_raw sensor_msgs/msg/Image "{height: 2, width: 2, encoding: bgr8, step: 6, data: [0,0,0,0,0,0,0,0,0,0,0,0]}"
  ```

### 3. Calibración de la cámara (`camera_calibration`)

<!-- TODO (Erlantz): comandos de calibración, tablero utilizado y dónde se guarda el resultado. -->

### 4. Aplicación de la calibración

<!-- TODO (Erlantz): cómo lanzar el nodo que aplica la calibración con OpenCV y qué publica. -->

## Tests de estilo

```bash
cd ~/ros_workspace
colcon test --packages-select practica2_vision
colcon test-result --verbose
```

## Herramientas útiles

- `ros2 run rqt_graph rqt_graph`: muestra los nodos activos y los topics que los conectan.
- `ros2 topic hz /image_raw`: frecuencia a la que llegan las imágenes.
