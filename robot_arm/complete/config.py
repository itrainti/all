"""
配置
"""
from pathlib import Path

config = {
    # API 配置
    'api': {
        'base_url':'https://open.bigmodel.cn/api/paas/v4',
        'zhipu_api_key': "ad1d301c72a4474a9a9c71405ad38a09.ybOouPQR28VvyahW",
        'zhipu_model': "glm-4v-flash",
        'temperature': 0.1,
        'max_turns': 10, # 最大连续对话轮数
    },

    # YOLO 配置
    'yolo': {
        'model': "yolov8n.pt",  # 最小最快 ~6MB
        'confidence': 0.5,  # 检测置信度阈值
    },

    # 摄像头配置
    'camera': {
        'id': 0, # 0=默认摄像头
        'width': 640, # 分辨率宽
        'height': 480,  # 分辨率高
    },

    # 串口配置
    'serial': {
        'port': "COM3",
        'baudrate': 115200,
    },

    # 舵机配置
    'servo': {
        'SERVO_MIN_US':500,   # 0°对应脉宽
        'SERVO_MAX_US':2500,  # 180°对应脉宽
        'min_angle': 0, # 安全角度下限
        'max_angle': 180, # 安全角度上限
        'max_speed':100,
        'joint_names': {
            0: "base",
            1: "mainarm",
            2: "horarm",
        },
        # 启动回零/初始姿态。夹爪舵机已拆掉（末端改成被动圆环），只剩三个可动关节。
        # ⚠️ 这张表现行串口路径**没有读**：固件用的是 esp32/main_serial.py 里的 defual_angles。
        #    这里留着是给 WiFi 那条线用的，改的时候两边别只改一处。
        'home': {
            "base": 0, "mainarm": 90, "horarm": 90,
        },
        # 每关节 offset：真实舵机角 = IK逻辑角 + offset（装架标定后填，默认0）
        'offset': {
            "base": 0, "mainarm": 0, "horarm": 0,
        },
    },

    # 标定数据
    'calibration': {
        'camera_matrix': None,
        'dist_coeffs': None,
    },

    # 工作空间
    'workspace': {
        'x_range': (0, 300),
        'y_range': (0, 200),
        'z_range': (0, 150),
    },
}

class Config:

    def __init__(self, config = config):
        self.config = config

        # API 配置
        api = config.get('api', {})
        self.zhipu_api_key = api.get('zhipu_api_key', '')
        # glm-4v-flash适合图像处理，但功能太差
        # glm-4.7-flash文本处理稍好，后续闭环之后可以开发为多agent系统
        self.base_url = api.get('base_url','')
        self.zhipu_model = api.get('zhipu_model', 'glm-4v-flash')
        self.api_temperature = api.get('temperature', 0.1)
        self.api_max_turns = api.get('max_turns', 10)

        # 摄像头配置
        camera = config.get('camera', {})
        self.camera_id = camera.get('id', 0)
        self.camera_width = camera.get('width', 640)
        self.camera_height = camera.get('height', 480)

        # YOLO 配置
        yolo = config.get('yolo', {})
        self.yolo_model = yolo.get('model', 'yolov8n.pt')
        self.yolo_confidence = yolo.get('confidence', 0.5)

        # 串口配置
        serial = config.get('serial', {})
        self.serial_port = serial.get('port', 'COM4')
        self.serial_baudrate = serial.get('baudrate', 115200)

        # 舵机配置
        servo = config.get('servo', {})
        self.servo_SERVO_MIN_US = servo.get('SERVO_MIN_US', 500)
        self.servo_SERVO_MAX_US = servo.get('SERVO_MAX_US', 2500)
        self.servo_min_angle = servo.get('min_angle', 0)
        self.servo_max_angle = servo.get('max_angle', 180)
        self.servo_max_speed = servo.get('max_speed', 100)
        self.joint_names = servo.get('joint_names', {
            0: "base",
            1: "mainarm",
            2: "horarm",
        })
        self.servo_home = servo.get('home', {
            "base": 90, "mainarm": 90, "horarm": 0,
        })
        self.servo_offset = servo.get('offset', {
            "base": 0, "mainarm": 0, "horarm": 0,
        })

        # 标定配置
        calibration = config.get('calibration', {})
        self.camera_matrix = calibration.get('camera_matrix', None)
        self.dist_coeffs = calibration.get('dist_coeffs', None)

        # 工作空间配置
        workspace = config.get('workspace', {})
        self.workspace_x_range = workspace.get('x_range', (0, 300))
        self.workspace_y_range = workspace.get('y_range', (0, 200))
        self.workspace_z_range = workspace.get('z_range', (0, 150))

    def settings(self):
        """打印所有配置项名称"""
        print("当前配置项：")
        for key in self.config.keys():
            print(f"  - {key}")