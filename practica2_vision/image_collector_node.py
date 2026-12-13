"""
Nodo de ROS 2 que ingiere imágenes de la cámara y almacena un número fijo de ellas.

El nodo se suscribe al topic de imágenes publicado por ``usb_cam``, convierte cada
mensaje a una imagen de OpenCV mediante ``cv_bridge`` y la guarda en disco sólo si es
suficientemente distinta de *todas* las imágenes guardadas hasta el momento. De este
modo se garantiza que las imágenes almacenadas sean diferentes entre sí, y no sólo
respecto a la anterior (por ejemplo, si la cámara se mueve y vuelve a la posición de
partida, la nueva imagen se descarta por parecerse a la primera).
"""

from pathlib import Path
from typing import Optional

import cv2
from cv_bridge import CvBridge, CvBridgeError
import numpy as np
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.subscription import Subscription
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
# Codificación de OpenCV: 3 canales de 8 bits en orden azul-verde-rojo, el que
# espera cv2.imwrite para guardar la imagen con los colores correctos.
OPENCV_ENCODING: str = 'bgr8'
# Nombre de cada imagen guardada. El relleno con ceros (01, 02, ...) mantiene el
# orden correcto al listar los archivos alfabéticamente.
IMAGE_FILE_NAME_TEMPLATE: str = 'image_{index:02d}.png'


class ImageCollectorNode(Node):
    """
    Suscriptor que almacena en disco un número fijo de imágenes distintas entre sí.

    Parámetros de ROS 2 que acepta el nodo:

    - ``image_topic``: topic del que se reciben las imágenes.
    - ``output_directory``: carpeta donde se guardan las imágenes.
    - ``images_to_capture``: número de imágenes que se almacenan antes de terminar.
    - ``min_mean_difference``: diferencia media mínima respecto a *cada una* de las
      imágenes ya guardadas para que una nueva imagen se considere distinta.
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
        # Versión en grises de cada imagen guardada. Toda imagen nueva se compara con
        # todas ellas; como mucho son ``images_to_capture`` (10), el coste es bajo.
        self._saved_gray_images: list[np.ndarray] = []

        self._subscription: Subscription = self.create_subscription(
            Image, self._image_topic, self._image_callback, SUBSCRIPTION_QUEUE_DEPTH)

        self.get_logger().info(
            f'Esperando imágenes en "{self._image_topic}". Se guardarán '
            f'{self._images_to_capture} imágenes distintas en "{self._output_directory}".')

    @property
    def is_finished(self) -> bool:
        """Indica si ya se han almacenado todas las imágenes solicitadas."""
        return self._saved_images_count >= self._images_to_capture

    @property
    def _saved_images_count(self) -> int:
        """Número de imágenes almacenadas hasta el momento."""
        return len(self._saved_gray_images)

    def _image_callback(self, message: Image) -> None:
        """
        Procesa cada mensaje recibido y lo guarda si es distinto de los ya guardados.

        Parameters
        ----------
        message : Image
            Imagen recibida en formato ``sensor_msgs/Image``.

        """
        if self.is_finished:
            return

        try:
            cv_image: np.ndarray = self._bridge.imgmsg_to_cv2(
                message, desired_encoding=OPENCV_ENCODING)
        except CvBridgeError as error:
            self.get_logger().error(f'No se pudo convertir la imagen: {error}')
            return

        # Se compara en escala de grises porque basta con la luminancia para detectar
        # cambios en la escena y reduce el cálculo a un solo canal.
        gray_image: np.ndarray = cv2.cvtColor(cv_image, cv2.COLOR_BGR2GRAY)
        if not self._is_different_from_all_saved(gray_image):
            return

        self._save_image(cv_image, gray_image)

    def _is_different_from_all_saved(self, gray_image: np.ndarray) -> bool:
        """
        Comprueba si la imagen difiere lo suficiente de todas las ya guardadas.

        Comparar sólo con la última guardada no basta: la imagen 3 podría ser casi
        igual que la 1 si la escena vuelve a su estado inicial. Por eso se exige que
        la diferencia supere el umbral frente a cada una de las imágenes guardadas.

        Parameters
        ----------
        gray_image : np.ndarray
            Imagen candidata en escala de grises.

        Returns
        -------
        bool
            ``True`` si todavía no hay imágenes guardadas o si la diferencia media
            por píxel con cada una de ellas supera el umbral configurado.

        """
        # all() devuelve True con la lista vacía, así que la primera imagen se acepta.
        return all(
            self._mean_difference(gray_image, saved_gray) >= self._min_mean_difference
            for saved_gray in self._saved_gray_images)

    @staticmethod
    def _mean_difference(first_image: np.ndarray, second_image: np.ndarray) -> float:
        """
        Calcula la diferencia media absoluta por píxel entre dos imágenes en grises.

        Parameters
        ----------
        first_image : np.ndarray
            Primera imagen en escala de grises.
        second_image : np.ndarray
            Segunda imagen en escala de grises, del mismo tamaño que la primera.

        Returns
        -------
        float
            Media de ``|first_image - second_image|``, entre 0 (idénticas) y 255.

        """
        # cv2.absdiff evita el desbordamiento que daría restar arrays uint8 con NumPy.
        return float(np.mean(cv2.absdiff(first_image, second_image)))

    def _save_image(self, cv_image: np.ndarray, gray_image: np.ndarray) -> None:
        """
        Guarda la imagen en disco con un nombre numerado y la registra como guardada.

        Parameters
        ----------
        cv_image : np.ndarray
            Imagen en formato BGR que se va a almacenar.
        gray_image : np.ndarray
            La misma imagen en escala de grises, que se conserva para comparar
            con ella las imágenes que lleguen después.

        """
        self._saved_gray_images.append(gray_image)
        file_path: Path = self._output_directory / IMAGE_FILE_NAME_TEMPLATE.format(
            index=self._saved_images_count)
        cv2.imwrite(str(file_path), cv_image)

        self.get_logger().info(
            f'Imagen {self._saved_images_count}/{self._images_to_capture} '
            f'guardada en "{file_path}".')


def main(args: Optional[list[str]] = None) -> None:
    """Arranca el nodo y lo mantiene activo hasta guardar todas las imágenes."""
    rclpy.init(args=args)
    node: ImageCollectorNode = ImageCollectorNode()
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
