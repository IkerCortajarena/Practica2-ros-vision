from setuptools import find_packages, setup

package_name = 'practica2_vision'

setup(
    name=package_name,
    version='0.0.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages',
            ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='Iker Cortajarena',
    maintainer_email='iker.cortajarena@opendeusto.es',
    description='Ingesta, calibración y procesamiento de imágenes de cámara con ROS 2',
    license='Apache-2.0',
    extras_require={
        'test': [
            'pytest',
        ],
    },
    entry_points={
        'console_scripts': [
            'image_collector = practica2_vision.image_collector_node:main',
        ],
    },
)
