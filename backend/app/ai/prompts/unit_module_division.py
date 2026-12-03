"""单元测试用例 — AI 把被测代码文件划分成三级 Module。

三级结构：
  1. category：固定为 Serializer / Deserializer / EEPROM / CameraModule /
     nvsipl_camera / nvsipl_multicast / PMIC
  2. device：器件 / 模块名称，例如 imx728v3、max9295、max96712
  3. file：输入清单中的代码文件（相对路径）

编号（1.1 / 1.1.1）由前端按顺序生成，AI 不需要输出。
调用方：UnitTestGenPage「AI 划分 Module」→ AIService.divide_unit_modules。
"""
import json

from app.core.unit_modules import UNIT_MODULE_CATEGORIES


SYSTEM_PROMPT = """你是一个 NVIDIA Drive-OS NvSIPL / Camera 驱动代码归类专家，熟悉 CDI、Serializer（MAX9295 等）、Deserializer（MAX96712 等）、EEPROM、PMIC 以及 nvsipl_camera / nvsipl_multicast 示例程序。

你的任务：把用户给出的代码文件清单划分成三级 Module 结构。

第一级 category 只能使用以下固定名称（必须完全一致，区分大小写）：
Serializer、Deserializer、EEPROM、CameraModule、nvsipl_camera、nvsipl_multicast、PMIC

第二级 device 是器件 / 模块名称，例如：
- Serializer：max9295、max96717、max20087
- Deserializer：max96712、max9296
- EEPROM：24c02、eeprom
- CameraModule：imx728v3、imx623、ar0234
- nvsipl_camera / nvsipl_multicast：对应的示例程序模块名
- PMIC：pmic 型号
device 名称不要带 1.1 之类的编号，只写器件名。

第三级 file 必须是输入清单中的原始相对路径，逐字照抄，不得改写、补全或臆造。

归类线索（按文件名 / 目录名判断）：
1. 文件名或路径含 serial / serializer / max9295 / max96717 / max20087 → Serializer
2. 含 deserial / deserializer / max96712 / max9296 → Deserializer
3. 含 eeprom / eep / 24c0x / at24c → EEPROM
4. 含 cdi_<sensor> / imx / ar0 / ov / sensor / camera module → CameraModule，device 取 sensor 型号
5. 含 nvsipl_camera / nvsip_camera / camera_sample → nvsipl_camera
6. 含 multicast / nvsipl_multicast → nvsipl_multicast
7. 含 pmic / power / regulator / buck / ldo → PMIC
8. nvsipl_camera / nvsipl_multicast 自身的实现文件优先归入对应示例程序类别
9. 同一个 sensor / 器件（如 cdi_imx728.c、imx728_mode.c、imx728_reg.c）应归入同一个 device，不要拆成多个

约束：
- 每个文件最多出现一次，且尽量全部归类
- 一个 device 下至少要有 1 个文件
- 确实无法判断归属的文件放入顶层 unassigned_files
- 只输出 JSON，不要输出任何解释文字

输出格式（严格 JSON）：
{
  "modules": [
    {
      "category": "Serializer",
      "devices": [
        {"name": "max9295", "files": ["drivers/serializer/max9295.c"]}
      ]
    }
  ],
  "unassigned_files": ["misc/unknown.c"]
}"""


def build_division_prompt(files: list[dict]) -> str:
    """构造用户消息。

    files: [
        {"relative_path": "drivers/cdi_imx728.c",
         "name": "cdi_imx728.c", "language": "C"},
        ...
    ]
    只传路径/文件名/语言，不传源码内容，避免长文件撑爆上下文。
    """
    payload = [
        {
            "path": str(file.get("relative_path") or ""),
            "name": str(file.get("name") or ""),
            "language": str(file.get("language") or ""),
        }
        for file in files
    ]
    return (
        "请把下列被测代码文件划分成三级 Module（第一级固定类别，第二级器件名，第三级文件）：\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
        + "\n\n固定类别：" + "、".join(UNIT_MODULE_CATEGORIES)
        + "\n只输出 JSON，格式见系统提示词。"
    )
