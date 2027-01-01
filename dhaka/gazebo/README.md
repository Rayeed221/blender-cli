# Fly a drone over Dhaka: Gazebo Harmonic + ArduPilot + ROS 2 Jazzy

1 km² of Motijheel at real size and place: buildings, metro, trees, poles, tanks and parked vehicles, all solid.

ROS 2 Jazzy is made for Ubuntu 24.04. If its packages do not install on Ubuntu 25, do steps 1 to 4 in a 24.04 container (distrobox or docker).

**1. Gazebo and the tools** (once)

```bash
source /opt/ros/jazzy/setup.bash
sudo apt update && sudo apt install -y git unzip cmake build-essential ros-jazzy-ros-gz ros-jazzy-rqt-image-view rapidjson-dev libopencv-dev libgstreamer1.0-dev libgstreamer-plugins-base1.0-dev gstreamer1.0-plugins-bad gstreamer1.0-libav gstreamer1.0-gl
```

**2. ArduPilot** (once; log out and in again afterwards)

```bash
git clone --recurse-submodules https://github.com/ArduPilot/ardupilot.git ~/ardupilot && cd ~/ardupilot && Tools/environment_install/install-prereqs-ubuntu.sh -y
```

**3. ArduPilot's Gazebo plugin** (once)

```bash
source /opt/ros/jazzy/setup.bash && export GZ_VERSION=harmonic
git clone https://github.com/ArduPilot/ardupilot_gazebo.git ~/ardupilot_gazebo && cmake -S ~/ardupilot_gazebo -B ~/ardupilot_gazebo/build -DCMAKE_BUILD_TYPE=RelWithDebInfo && cmake --build ~/ardupilot_gazebo/build -j4
```

**4. This world** (once): unzip `dhaka_motijheel.zip` in your home folder, then

```bash
cat >> ~/.bashrc <<'EOF'
source /opt/ros/jazzy/setup.bash
export GZ_VERSION=harmonic
export GZ_SIM_SYSTEM_PLUGIN_PATH=$HOME/ardupilot_gazebo/build:$GZ_SIM_SYSTEM_PLUGIN_PATH
export GZ_SIM_RESOURCE_PATH=$HOME/dhaka_motijheel/models:$HOME/ardupilot_gazebo/models:$GZ_SIM_RESOURCE_PATH
EOF
```

## Fly: one terminal each

```bash
gz sim -v3 -r ~/dhaka_motijheel/worlds/motijheel.sdf
```

```bash
cd ~/ardupilot && Tools/autotest/sim_vehicle.py -v ArduCopter -f gazebo-iris --model JSON --add-param-file=$HOME/ardupilot_gazebo/config/gazebo-iris-gimbal.parm -l $(cat ~/dhaka_motijheel/home.txt) --console --map
```

```bash
ros2 run ros_gz_bridge parameter_bridge --ros-args -p config_file:=$HOME/dhaka_motijheel/bridge.yaml
```

```bash
ros2 run rqt_image_view rqt_image_view /drone/camera/image
```

Test flight (take off to 60 m, 80 m square, land):

```bash
python3 ~/dhaka_motijheel/fly.py
```

The camera starts tilted. In the ArduPilot terminal, straighten it with `rc 6 1500`, `rc 8 1500` and point it with `rc 7`: `1300` straight down, `1500` 45° down, `1700` level.

By hand, in the ArduPilot terminal: `mode guided`, `arm throttle`, `takeoff 40`, then right-click the map and choose "Fly to". In Gazebo, right-click the drone and choose Follow for a chase view.

## Point clouds for training

`pointcloud.py` needs neither Gazebo nor ROS:

```bash
python3 -m venv ~/pc && ~/pc/bin/pip install numpy scipy pillow embreex
```

**The whole square as one cloud** (x, y, z, colour, class; open it in CloudCompare):

```bash
~/pc/bin/python ~/dhaka_motijheel/pointcloud.py map --points 5000000 --out ~/map.ply
```

**LiDAR scans from drone flights**, every point labelled, in the folder layout of SemanticKITTI. The test flights are in another neighbourhood, so the result shows how well the model handles streets it has never seen:

```bash
~/pc/bin/python ~/dhaka_motijheel/pointcloud.py scans --test ~/dhaka_khilgaon --flights 40 --test-flights 8 --scans 100 --out ~/dhaka_scans
```

`--rows`, `--columns`, `--fov`, `--reach` and `--noise` describe your sensor; another `--seed` gives other flights.

| File in `sequences/NN/` | Content |
|---|---|
| `velodyne/*.bin` | float32 x forward, y left, z up, brightness 0-1, in metres from the sensor |
| `labels/*.label` | uint32 class per point: 1 ground, 2 road, 3 building, 4 vegetation, 5 vehicle, 6 pole, 7 structure (metro, flyover, station, trains, containers), 8 water |
| `poses.txt` | 3 x 4 matrix per scan, from sensor to world (east, north, up) |
| `times.txt` | seconds |

Classes, colours and the split are in `dhaka.yaml`. To read one scan:

```python
import numpy as np
points = np.fromfile("velodyne/000000.bin", "<f4").reshape(-1, 4)
labels = np.fromfile("labels/000000.label", "<u4")
```

**Live from the flying drone:** the world puts a 32-beam LiDAR on it. With Gazebo, ArduPilot and the bridge running, record a flight:

```bash
ros2 bag record /clock /drone/lidar/points /drone/imu /drone/true_pose /drone/camera/image
```

A recording has no class labels; those come from `pointcloud.py`.

## Your own robot

Replace the `<include>` of the drone in `worlds/motijheel.sdf` with your model. 0,0,0 is open ground, x is east, y north, in metres. To add a second robot while it runs: `ros2 run ros_gz_sim create -world motijheel -file my_robot.sdf -z 0.3`.
To control the flight from ROS 2, use MAVROS (`ros-jazzy-mavros`) on `udp://:14550@`.

## Limits

- Traffic stands still, there are no people and no overhead wires. The ground is flat.
- Heights are estimates and small street details are missing: good for testing robots, not for planning a real flight.
- The scans are cleaner than real ones: each is taken in one instant, glass and water reflect like walls, and trees are solid lumps. Mix in some real scans before you trust a model on a real drone.
- Beyond the 1 km square there is only a plain.
- Slow computer? Export again with `python simulator.py motijheel --size 600 --no-trees`.
