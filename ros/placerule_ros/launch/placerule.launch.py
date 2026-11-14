# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    default_params = os.path.join(get_package_share_directory("placerule_ros"), "config", "hotel_eg.yaml")
    params = LaunchConfiguration("params_file")
    return LaunchDescription([
        DeclareLaunchArgument("params_file", default_value=default_params),
        Node(package="placerule_ros", executable="placerule_node", name="placerule", parameters=[params],
             output="screen"),
    ])
