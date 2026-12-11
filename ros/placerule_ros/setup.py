# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
from setuptools import setup

package_name = "placerule_ros"

setup(
    name=package_name,
    version="0.1.0",
    packages=[package_name],
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
        ("share/" + package_name + "/launch", ["launch/placerule.launch.py"]),
        ("share/" + package_name + "/config", ["config/hotel_eg.yaml", "config/nav2_filters.yaml"]),
    ],
    install_requires=["setuptools", "placerule"],
    zip_safe=True,
    maintainer="irot",
    maintainer_email="hello@irot.com",
    description="Placerule reader for ROS 2 / Nav2",
    license="Apache-2.0",
    entry_points={"console_scripts": ["placerule_node = placerule_ros.node:main"]},
)
