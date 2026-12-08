from setuptools import find_packages, setup

package_name = 'HealthBot'

setup(
    name=package_name,
    version='0.0.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages',
            ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        ('share/' + package_name + '/launch', ['launch/healthbot.launch.py']),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='detch',
    maintainer_email='thanadetch.m@gmail.com',
    description='TODO: Package description',
    license='TODO: License declaration',
    extras_require={
        'test': [
            'pytest',
        ],
    },
    entry_points={
        'console_scripts': [
            'FSM = HealthBot.FSM:main',
            'mmwave = HealthBot.mmwave_node:main',
            'camera = HealthBot.camera_node:main',
            'esp32 = HealthBot.esp32_node:main',
            'emotion = HealthBot.emotion_node:main',
            'rppg = HealthBot.rppg_node:main',
            'face = HealthBot.face_node:main',
        ],
    },
)
