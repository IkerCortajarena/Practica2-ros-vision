"""
Nodo de ROS 2 que corrige la distorsión de la cámara aplicando su calibración con OpenCV.

Lee los parámetros intrínsecos (matriz K y coeficientes de distorsión) del YAML
generado por ``camera_calibration``, se suscribe a las imágenes originales, las
convierte a OpenCV con ``cv_bridge``, las corrige con ``cv2.remap`` y publica el
resultado como un nuevo topic de ROS 2.
"""

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Optional

from ament_index_python.packages import get_package_share_directory
import cv2
from cv_bridge import CvBridge, CvBridgeError
import numpy as np
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.publisher import Publisher
from rclpy.subscription import Subscription
from sensor_msgs.msg import Image
import yaml

PACKAGE_NAME: str = 'practica2_vision'
DEFAULT_CALIBRATION_FILE: str = os.path.join(
    get_package_share_directory(PACKAGE_NAME), 'config', 'camera_calibration.yaml')
DEFAULT_INPUT_TOPIC: str = '/image_raw'
DEFAULT_OUTPUT_TOPIC: str = '/image_rectified'
# Parámetro "alpha" de cv2.getOptimalNewCameraMatrix: 0 recorta la imagen corregida
# para que no aparezcan bordes negros; 1 conserva todos los píxeles originales.
DEFAULT_ALPHA: float = 0.0
QUEUE_DEPTH: int = 10
# Codificación de OpenCV: 3 canales de 8 bits en orden azul-verde-rojo.
OPENCV_ENCODING: str = 'bgr8'
CAMERA_MATRIX_SHAPE: tuple[int, int] = (3, 3)
# Evita llenar la consola si llegan muchas imágenes de tamaño incorrecto seguidas.
WARNING_THROTTLE_SECONDS: float = 5.0


@dataclass(frozen=True)
class CameraCalibration:
    """
    Parámetros intrínsecos de una cámara calibrada.

    Attributes
    ----------
    image_width : int
        Ancho en píxeles de las imágenes con las que se calibró.
    image_height : int
        Alto en píxeles de las imágenes con las que se calibró.
    camera_matrix : np.ndarray
        Matriz intrínseca K (3x3) con las focales ``fx``, ``fy`` y el centro
        óptico ``cx``, ``cy``.
    distortion_coefficients : np.ndarray
        Coeficientes de distorsión del modelo ``plumb_bob``: k1, k2, p1, p2, k3.

    """

    image_width: int
    image_height: int
    camera_matrix: np.ndarray
    distortion_coefficients: np.ndarray

    @property
    def image_size(self) -> tuple[int, int]:
        """Tamaño de imagen ``(ancho, alto)``, en el orden que espera OpenCV."""
        return (self.image_width, self.image_height)

    @classmethod
    def from_yaml(cls, file_path: Path) -> 'CameraCalibration':
        """
        Crea la calibración a partir del YAML generado por ``camera_calibration``.

        Parameters
        ----------
        file_path : Path
            Ruta del archivo YAML (formato ``ost.yaml`` de ROS).

        Returns
        -------
        CameraCalibration
            Calibración con los valores leídos del archivo.

        Raises
        ------
        OSError
            Si el archivo no existe o no se puede leer.
        KeyError
            Si al archivo le falta alguno de los campos necesarios.

        """
        with open(file_path, encoding='utf-8') as calibration_file:
            calibration_data: dict = yaml.safe_load(calibration_file)

        # En el YAML las matrices se guardan como listas planas en el campo 'data'.
        camera_matrix = np.array(
            calibration_data['camera_matrix']['data'],
            dtype=np.float64).reshape(CAMERA_MATRIX_SHAPE)
        distortion_coefficients = np.array(
            calibration_data['distortion_coefficients']['data'], dtype=np.float64)

        return cls(
            image_width=int(calibration_data['image_width']),
            image_height=int(calibration_data['image_height']),
            camera_matrix=camera_matrix,
            distortion_coefficients=distortion_coefficients)


class ImageRectifierNode(Node):
    """
    Nodo que corrige la distorsión de las imágenes de la cámara.

    Parámetros de ROS 2 que acepta el nodo:

    - ``calibration_file``: YAML con la calibración de la cámara.
    - ``input_topic``: topic del que se reciben las imágenes originales.
    - ``output_topic``: topic en el que se publican las imágenes corregidas.
    - ``alpha``: entre 0 (recorta los bordes negros) y 1 (conserva todos los
      píxeles originales).
    """

    def __init__(self) -> None:
        """Carga la calibración, precalcula la corrección y crea publicador y suscriptor."""
        super().__init__('image_rectifier')

        calibration_file: Path = Path(self.declare_parameter(
            'calibration_file', DEFAULT_CALIBRATION_FILE).value)
        input_topic: str = self.declare_parameter('input_topic', DEFAULT_INPUT_TOPIC).value
        output_topic: str = self.declare_parameter('output_topic', DEFAULT_OUTPUT_TOPIC).value
        alpha: float = self.declare_parameter('alpha', DEFAULT_ALPHA).value

        self._calibration: CameraCalibration = CameraCalibration.from_yaml(calibration_file)
        self._map_x, self._map_y = self._build_undistort_maps(alpha)

        self._bridge: CvBridge = CvBridge()
        self._publisher: Publisher = self.create_publisher(Image, output_topic, QUEUE_DEPTH)
        self._subscription: Subscription = self.create_subscription(
            Image, input_topic, self._image_callback, QUEUE_DEPTH)

        self.get_logger().info(
            f'Calibración cargada de "{calibration_file}". Corrigiendo "{input_topic}" '
            f'y publicando en "{output_topic}".')

    def _build_undistort_maps(self, alpha: float) -> tuple[np.ndarray, np.ndarray]:
        """
        Precalcula a qué píxel de la imagen original corresponde cada píxel corregido.

        La calibración no cambia durante la ejecución, así que estos mapas se calculan
        una sola vez. Después, en cada imagen sólo hay que aplicarlos con
        ``cv2.remap``, que es mucho más rápido que llamar a ``cv2.undistort`` (que
        recalcula los mismos mapas en cada llamada).

        Parameters
        ----------
        alpha : float
            Entre 0 (recorta los bordes negros) y 1 (conserva todos los píxeles).

        Returns
        -------
        tuple[np.ndarray, np.ndarray]
            Mapas de coordenadas ``x`` e ``y`` para ``cv2.remap``.

        """
        calibration: CameraCalibration = self._calibration
        # Matriz de cámara de la imagen corregida: ajusta el zoom según alpha.
        new_camera_matrix, _ = cv2.getOptimalNewCameraMatrix(
            calibration.camera_matrix, calibration.distortion_coefficients,
            calibration.image_size, alpha, calibration.image_size)

        # R = None: cámara monocular, no hay que rotar la imagen (sólo en estéreo).
        map_x, map_y = cv2.initUndistortRectifyMap(
            calibration.camera_matrix, calibration.distortion_coefficients, None,
            new_camera_matrix, calibration.image_size, cv2.CV_32FC1)
        return map_x, map_y

    def _image_callback(self, message: Image) -> None:
        """
        Corrige la distorsión de una imagen recibida y publica el resultado.

        Parameters
        ----------
        message : Image
            Imagen original en formato ``sensor_msgs/Image``.

        """
        if (message.width, message.height) != self._calibration.image_size:
            # Los mapas sólo son válidos para la resolución con la que se calibró.
            self.get_logger().warning(
                f'Imagen de {message.width}x{message.height} ignorada: la calibración '
                f'es para {self._calibration.image_width}x{self._calibration.image_height}.',
                throttle_duration_sec=WARNING_THROTTLE_SECONDS)
            return

        try:
            raw_image: np.ndarray = self._bridge.imgmsg_to_cv2(
                message, desired_encoding=OPENCV_ENCODING)
        except CvBridgeError as error:
            self.get_logger().error(f'No se pudo convertir la imagen: {error}')
            return

        rectified_image: np.ndarray = cv2.remap(
            raw_image, self._map_x, self._map_y, cv2.INTER_LINEAR)

        rectified_message: Image = self._bridge.cv2_to_imgmsg(
            rectified_image, encoding=OPENCV_ENCODING)
        # Se conserva la cabecera (marca de tiempo y frame) de la imagen original
        # para que otros nodos puedan emparejar la imagen corregida con la original.
        rectified_message.header = message.header
        self._publisher.publish(rectified_message)


def main(args: Optional[list[str]] = None) -> None:
    """Arranca el nodo y lo mantiene activo hasta que se interrumpe."""
    rclpy.init(args=args)
    node: ImageRectifierNode = ImageRectifierNode()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        # En Jazzy, Ctrl+C puede llegar como cualquiera de las dos excepciones.
        node.get_logger().info('Nodo detenido por el usuario.')
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
