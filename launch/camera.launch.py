"""
Launch file que arranca el publicador de imágenes de la cámara.

Lanza el nodo ``usb_cam`` cargando sus parámetros desde
``config/usb_cam_params.yaml`` del paquete. Las imágenes se publican en
``/image_raw``. La ruta del archivo de parámetros puede sustituirse al lanzar
con ``params_file:=<ruta>``.
"""

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node

PACKAGE_NAME: str = 'practica2_vision'
CONFIG_DIRECTORY: str = 'config'
USB_CAM_PARAMS_FILE: str = 'usb_cam_params.yaml'
PARAMS_FILE_ARGUMENT: str = 'params_file'


def generate_launch_description() -> LaunchDescription:
    """
    Construye la descripción de lanzamiento del publicador de la cámara.

    Returns
    -------
    LaunchDescription
        Descripción con el argumento ``params_file`` y el nodo ``usb_cam``.

    """
    default_params_path: str = os.path.join(
        get_package_share_directory(PACKAGE_NAME), CONFIG_DIRECTORY, USB_CAM_PARAMS_FILE)

    params_file_argument: DeclareLaunchArgument = DeclareLaunchArgument(
        PARAMS_FILE_ARGUMENT,
        default_value=default_params_path,
        description='Archivo YAML con los parámetros de usb_cam.')

    usb_cam_node: Node = Node(
        package='usb_cam',
        executable='usb_cam_node_exe',
        name='usb_cam',
        parameters=[LaunchConfiguration(PARAMS_FILE_ARGUMENT)],
        output='screen')

    return LaunchDescription([params_file_argument, usb_cam_node])
