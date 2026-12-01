"""
Nodo de ROS 2 que ingiere imágenes de la cámara y almacena un número fijo de ellas.

El nodo se suscribe al topic de imágenes publicado por ``usb_cam``, convierte cada
mensaje a una imagen de OpenCV mediante ``cv_bridge`` y la guarda en disco sólo si es
suficientemente distinta de la última imagen guardada. De este modo se garantiza que
las imágenes almacenadas no sean fotogramas repetidos de una escena estática.
"""

from pathlib import Path
from typing import Optional

import cv2
from cv_bridge import CvBridge, CvBridgeError
import numpy as np
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from sensor_msgs.msg import Image

DEFAULT_IMAGE_TOPIC: str = '/image_raw'
DEFAULT_OUTPUT_DIRECTORY: str = '~/ros_workspace/captured_images'
DEFAULT_IMAGES_TO_CAPTURE: int = 10
# Diferencia media mínima (escala 0-255 por píxel) entre dos imágenes en escala de
# grises para considerarlas distintas. El ruido del sensor de una webcam con la
# escena quieta suele quedar por debajo de 2-3, así que 10 exige un cambio real.
DEFAULT_MIN_MEAN_DIFFERENCE: float = 10.0
# Profundidad de la cola del suscriptor: sólo interesa el fotograma más reciente.
SUBSCRIPTION_QUEUE_DEPTH: int = 10
IMAGE_FILE_EXTENSION: str = '.png'


class ImageCollectorNode(Node):
    """
    Suscriptor que almacena en disco un número fijo de imágenes distintas entre sí.

    Parámetros de ROS 2 que acepta el nodo:

    - ``image_topic``: topic del que se reciben las imágenes.
    - ``output_directory``: carpeta donde se guardan las imágenes.
    - ``images_to_capture``: número de imágenes que se almacenan antes de terminar.
    - ``min_mean_difference``: diferencia media mínima respecto a la última imagen
      guardada para que una nueva imagen se considere distinta.
    """

    def __init__(self) -> None:
        """Declara los parámetros, prepara la carpeta de salida y crea el suscriptor."""
        super().__init__('image_collector')

        self._image_topic: str = self.declare_parameter(
            'image_topic', DEFAULT_IMAGE_TOPIC).value
        self._output_directory: Path = Path(self.declare_parameter(
            'output_directory', DEFAULT_OUTPUT_DIRECTORY).value).expanduser()
        self._images_to_capture: int = self.declare_parameter(
            'images_to_capture', DEFAULT_IMAGES_TO_CAPTURE).value
        self._min_mean_difference: float = self.declare_parameter(
            'min_mean_difference', DEFAULT_MIN_MEAN_DIFFERENCE).value

        self._output_directory.mkdir(parents=True, exist_ok=True)

        self._bridge: CvBridge = CvBridge()
        self._saved_images_count: int = 0
        # Última imagen guardada (en grises), usada como referencia de comparación.
        self._last_saved_gray: Optional[np.ndarray] = None

        self._subscription = self.create_subscription(
            Image, self._image_topic, self._image_callback, SUBSCRIPTION_QUEUE_DEPTH)

        self.get_logger().info(
            f'Esperando imágenes en "{self._image_topic}". Se guardarán '
            f'{self._images_to_capture} imágenes distintas en "{self._output_directory}".')

    @property
    def is_finished(self) -> bool:
        """Indica si ya se han almacenado todas las imágenes solicitadas."""
        return self._saved_images_count >= self._images_to_capture

    def _image_callback(self, message: Image) -> None:
        """
        Procesa cada mensaje recibido y lo guarda si es distinto del anterior.

        Parameters
        ----------
        message : Image
            Imagen recibida en formato ``sensor_msgs/Image``.

        """
        if self.is_finished:
            return

        try:
            # 'bgr8' es el orden de canales que espera OpenCV para guardar en disco.
            cv_image: np.ndarray = self._bridge.imgmsg_to_cv2(
                message, desired_encoding='bgr8')
        except CvBridgeError as error:
            self.get_logger().error(f'No se pudo convertir la imagen: {error}')
            return

        if not self._is_different_from_last_saved(cv_image):
            return

        self._save_image(cv_image)

    def _is_different_from_last_saved(self, cv_image: np.ndarray) -> bool:
        """
        Comprueba si la imagen difiere lo suficiente de la última guardada.

        Se compara en escala de grises porque basta con la luminancia para detectar
        cambios en la escena y reduce el cálculo a un solo canal.

        Parameters
        ----------
        cv_image : np.ndarray
            Imagen candidata en formato BGR.

        Returns
        -------
        bool
            ``True`` si es la primera imagen o si la diferencia media por píxel
            supera el umbral configurado.

        """
        gray_image: np.ndarray = cv2.cvtColor(cv_image, cv2.COLOR_BGR2GRAY)

        if self._last_saved_gray is None:
            self._last_saved_gray = gray_image
            return True

        mean_difference: float = float(
            np.mean(cv2.absdiff(gray_image, self._last_saved_gray)))
        if mean_difference < self._min_mean_difference:
            return False

        self._last_saved_gray = gray_image
        return True

    def _save_image(self, cv_image: np.ndarray) -> None:
        """
        Guarda la imagen en disco con un nombre numerado y actualiza el contador.

        Parameters
        ----------
        cv_image : np.ndarray
            Imagen en formato BGR que se va a almacenar.

        """
        self._saved_images_count += 1
        # El relleno con ceros mantiene el orden correcto al listar los archivos.
        file_path: Path = self._output_directory / (
            f'image_{self._saved_images_count:02d}{IMAGE_FILE_EXTENSION}')
        cv2.imwrite(str(file_path), cv_image)

        self.get_logger().info(
            f'Imagen {self._saved_images_count}/{self._images_to_capture} '
            f'guardada en "{file_path}".')


def main(args: Optional[list[str]] = None) -> None:
    """Arranca el nodo y lo mantiene activo hasta guardar todas las imágenes."""
    rclpy.init(args=args)
    node = ImageCollectorNode()
    try:
        # Se usa spin_once en lugar de spin para poder salir del bucle en cuanto
        # se alcanza el número de imágenes pedido, sin depender de Ctrl+C.
        while rclpy.ok() and not node.is_finished:
            rclpy.spin_once(node)
        node.get_logger().info('Captura completada.')
    except (KeyboardInterrupt, ExternalShutdownException):
        # En Jazzy, Ctrl+C apaga el contexto de rclpy y spin_once lanza
        # ExternalShutdownException en lugar de KeyboardInterrupt.
        node.get_logger().info('Captura interrumpida por el usuario.')
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
