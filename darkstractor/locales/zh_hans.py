# SPDX-FileCopyrightText: 2026 BOTProT800
# SPDX-License-Identifier: MIT

"""Textos en chino simplificado (zh-Hans).

Borrador sin revisar todavía por una persona nativa. Las convenciones son las
habituales del software en China continental:

- Puntuación de ancho completo dentro de las frases (，：；（）、。？), y un
  espacio entre los ideogramas y las cifras o palabras latinas.
- Los recuentos llevan el clasificador 个 ("{count:,} 个条目").
- No se traducen los nombres propios ni los formatos: Darksiders II
  Deathinitive Edition, manifest.bin, OBP, UPAK, DDS, BOD, OpenGL, zlib,
  Mipmap, Alpha, Wwise SoundBank.

Glosario, para que un mismo término no cambie de un texto a otro:

    contenedor 容器 · paquete 包 · segmento 段 · entrada 条目 · recurso 资源
    miembro 成员 · archivo 文件 · carpeta 文件夹 · instalación 安装目录
    salida 输出目录 · extraer 提取 · analizar 扫描 · filtrar 筛选
    textura 纹理 · modelo 模型 · objeto 对象 · material 材质 · pieza 部件
    submalla 子网格 · vértice 顶点 · triángulo 三角形 · alambre 线框
    vista previa 预览 · visor 查看器 · cabecera 头部 · tabla 表
    bloque/chunk 数据块 · payload 数据区 · flujo 流 · banco de sonido 音频库
    desplazamiento 偏移 · firma 签名 · marcador 标记 · truncado 已截断
    hueso 骨骼 · paleta de huesos 骨骼表 · pose de bind 绑定姿势
    exportar 导出 · esqueleto 骨架 · nodo 节点 · escala 缩放比例
"""

from __future__ import annotations

MESSAGES: dict[str, str] = {
    # Ventana principal.
    "gui.subtitle": "Darksiders II Deathinitive Edition 资源提取工具",
    "gui.language": "语言",
    "gui.installation": "安装目录",
    "gui.output": "输出目录",
    "gui.browse": "浏览…",
    "gui.scan": "扫描",
    "gui.containers": "容器",
    "gui.files": "文件",
    "gui.col_name": "名称",
    "gui.col_type": "类型",
    "gui.col_files": "文件数",
    "gui.col_size": "大小",
    "gui.col_offset": "偏移",
    "gui.col_path": "路径",
    "gui.back": "← 返回",
    "gui.open_package": "打开包",
    "gui.view": "查看",
    "gui.export_glb": "导出 GLB…",
    "gui.filter": "筛选",
    "gui.split_internal": "拆分内部资源（DDS、.2、BMAT、O3D 等）",
    "gui.if_exists": "若已存在：",
    "gui.collision_rename": "重命名",
    "gui.collision_skip": "跳过",
    "gui.collision_overwrite": "覆盖",
    "gui.extract_selection": "提取所选",
    "gui.extract_visible": "提取可见项",
    "gui.cancel": "取消",
    "gui.game_folder_title": "Darksiders II Deathinitive Edition 文件夹",
    "gui.output_folder_title": "输出文件夹",
    # Barra de estado y resumen.
    "summary.not_scanned": "尚未扫描",
    "summary.totals": "{archives} 个容器  •  {entries:,} 个条目  •  {size}",
    "status.ready": "请选择安装目录，然后点击“扫描”",
    "status.game_not_found": "此处未找到游戏：请选择游戏的安装文件夹，然后点击“扫描”",
    "status.progress": "{percent:.1f}%  •  已读取 {done} / {total}",
    "status.reading_manifest": "正在读取 manifest.bin…",
    "status.scan_done": "扫描完成",
    "status.archive": "{name}：{note}",
    "status.visible_entries": "{context}：{count:,} 个可见条目",
    "status.reading": "正在读取 {name}…",
    "status.internal_resources": "{name}：{count:,} 个内部资源",
    "status.extraction_done": "提取完成",
    "status.processing": "正在处理 {count:,} 个条目…",
    "status.cancelling": "正在取消，当前数据块完成后停止…",
    "status.cancelled": "提取已取消",
    "status.exporting": "正在导出为 GLB…",
    "status.export_progress": "{percent:.1f}%  •  {name}（第 {number} 个，共 {total} 个）",
    "status.export_done": "导出完成",
    "status.export_cancelled": "导出已取消",
    "status.preview": "{name}：{label}，{width}x{height}",
    "status.preview_failed": "无法打开预览",
    "status.model": "{name}：{parts} 个部件，{vertices:,} 个顶点，{triangles:,} 个三角形",
    "status.gl_unavailable": "OpenGL 不可用：请将该模型导出为 GLB，在其他程序中查看",
    "status.error": "操作因出错而终止",
    # Diálogos.
    "dialog.select_viewable": "请从列表中选择一个纹理、模型或对象。",
    "dialog.not_viewable": (
        "只能查看包内的 DDS 纹理、.2 模型和 .o3d 对象。\n\n"
        "请打开包并从中选择一个。"
    ),
    "dialog.gl_unavailable": (
        "无法在此计算机上启动 OpenGL，因此无法在这里显示该模型。\n\n"
        "{error}\n\n"
        "请改为将其导出为 GLB：该文件可在 Blender 或其他任何 3D 软件中打开。"
    ),
    "dialog.select_package": "请选择一个 UPAK 包以打开它。",
    "dialog.no_table_title": "包没有内部表",
    "dialog.no_table": "此段没有可拆分的 Deathinitive 表。\n\n{error}",
    "dialog.select_files": "请从列表中选择一个或多个文件。",
    "dialog.select_models": (
        "请选择一个或多个 .2 模型或 .o3d 对象。\n\n"
        "它们位于包内：请先打开一个包，再在其中选择。"
    ),
    "dialog.confirm_title": "确认提取",
    "dialog.confirm": "将处理 {count:,} 个条目（压缩大小 {size}）。\n\n是否继续？",
    "dialog.files_written": "{message}。\n\n已写入文件：{count} 个",
    "dialog.export_failed": (
        "{message}。\n\n"
        "已写入文件：{count}\n未导出：{failed}。原因见日志。"
    ),
    # Vista previa.
    "preview.title": "预览",
    "preview.title_named": "预览 — {name}",
    "preview.view": "显示",
    "preview.mode_color": "颜色",
    "preview.mode_opaque": "无 Alpha",
    "preview.mode_alpha": "仅 Alpha",
    "preview.fit": "适应窗口",
    "preview.full_detail": "完整细节",
    "preview.mipmaps": "{count} 级 Mipmap",
    "preview.no_mipmaps": "无 Mipmap",
    "preview.with_alpha": "含 Alpha",
    "preview.opaque": "不透明",
    "preview.reduced": "缩小视图 {width}x{height}",
    "preview.reduced_mipmap": "缩小视图 {width}x{height}（Mipmap {level}）",
    "preview.capped": "{detail}，已是预览的最大尺寸",
    "preview.complete": "完整细节",
    # Visor 3D.
    "viewer.title": "模型查看器",
    "viewer.title_named": "模型查看器 — {name}",
    "viewer.frame": "适配视图",
    "viewer.wireframe": "线框",
    "viewer.solid": "实体",
    "viewer.hide_textures": "隐藏纹理",
    "viewer.show_textures": "显示纹理",
    "viewer.textures": "{found} / {total} 个材质有纹理",
    "viewer.hint": "左键：旋转  •  右键：平移  •  滚轮：缩放",
    "viewer.parts": "部件",
    "viewer.col_part": "部件",
    "viewer.col_vertices": "顶点",
    "viewer.col_triangles": "三角形",
    "viewer.counts": "{vertices:,} 个顶点  •  {triangles:,} 个三角形",
    "viewer.counts_hidden": (
        "{vertices:,} / {total_vertices:,} 个顶点  •  {triangles:,} / {total_triangles:,} 个三角形"
    ),
    "viewer.missing": "{count} 个部件位于其他包中，未显示",
    "viewer.renderer": "OpenGL 渲染器：{renderer}",
    # Diálogo de exportación a GLB.
    "export.title": "导出为 GLB",
    "export.count": "{count:,} 个模型",
    "export.output": "输出目录：{path}",
    "export.scale": "缩放比例",
    "export.scale_hint": "1 表示保留游戏单位，其他程序会将其视为米。设为 0.03 时，Death 身高接近 2 米。",
    "export.bad_scale": "缩放比例必须是大于 0 的数字。",
    "export.side": "纹理最大边长",
    "export.side_hint": "一张 2048 px 的纹理约需三秒，4096 px 的则超过十秒。",
    "export.start": "导出",
    # Tipos de recurso OBP. Los formatos (DDS, BMAT…) no llevan clave.
    "kind.model": "模型",
    "kind.lighting": "光照",
    "kind.collision": "碰撞",
    "kind.font": "字体",
    "kind.animation": "动画",
    "kind.localization": "本地化",
    "kind.unknown": "类型 {number}",
    # Notas de cada contenedor.
    "note.manifest": "由 manifest.bin 命名的资源",
    "note.anim_streams": "无目录：逐个恢复 zlib 流",
    "note.video": "Bink 视频和字幕",
    "note.loose": "media 中的独立文件（原样复制）",
    # Formatos DDS sin comprimir.
    "dds.luminance": "亮度 {bits} 位",
    "dds.rgb": "RGB {bits} 位",
    "binary.default_label": "文件",
    # Registro.
    "log.preview_error": "预览：{error}",
    "log.scan_done": "扫描完成：{count} 个容器",
    "log.files_written": "完成：已写入 {count} 个文件",
    "log.bank_unreadable": "无法读取音频库 {name}：{error}",
    "log.bank_split": "音频库 {name}：{count} 个 .wem 已拆分到 {folder}",
    "log.model_exported": "模型 {name}：{submeshes} 个子网格，{vertices:,} 个顶点，{triangles:,} 个三角形",
    "log.model_unreadable": "模型 {name} 未转换为 OBJ：{error}",
    "log.materials_unreadable": "无法读取该包的材质：{error}",
    "log.glb_exporting": "正在将 {name} 导出为 GLB",
    "log.glb_rigged": "GLB {name}：使用 {rig} 的骨架（{joints} 个节点），{textured} / {materials} 个材质有纹理，{size}",
    "log.glb_static": "GLB {name}：{textured} / {materials} 个材质有纹理，{size}",
    "log.glb_loose_bones": "未找到 {name} 的骨架：其 {count} 根骨骼导出后没有层级",
    "log.glb_missing": "{name} 使用了其他包中的 {count} 个部件，这些部件不会导出",
    "log.glb_covered": "{name} 不再重复导出：同名的 .o3d 已完整包含它",
    "log.glb_failed": "{name} 未导出：{error}",
    "log.glb_ignored": "所选条目中有 {count} 个既不是模型也不是对象，不会导出",
    "log.extracted": "已提取：{name}",
    "log.extracted_size": "已提取：{name}（{size}）",
    "log.extracted_stream": "已提取 {name}：{size}",
    "log.extracted_raw": "已提取（未解压）：{name}",
    "log.skipped_exists": "已跳过（已存在）：{name}",
    "log.no_table": "没有可用的内部表（{error}）；正在恢复整个 BOD",
    "log.deathinitive_table": "Deathinitive 表：{count} 个内部资源",
    "log.stream": "流 {index}：0x{offset:x}，{size}",
    "log.processing": "正在处理 {name}",
    "log.processing_internal": "正在处理 {name} 的内部资源",
    # Errores de la extracción.
    "error.manifest_missing": "在 {path} 中找不到 media\\manifest.bin",
    "error.not_game": "该文件夹看起来不是 Darksiders II Deathinitive Edition 的安装目录",
    "error.unsafe_path": "归档中的路径不安全：{name}",
    "error.empty_output_name": "输出名称为空",
    "error.unsafe_output_path": "输出路径不安全：{name}",
    "error.duplicate_name": "无法解决重名问题：{name}",
    "error.not_obp": "所选条目不是 OBP 包",
    "error.too_large": "{name} 大小为 {size}，不会载入内存",
    "error.short_read": "{name} 读取不完整",
    "error.member_missing": "该包中已不存在成员 {index}",
    "error.member_without_chunk": "成员 {name} 没有自己的数据块",
    "error.member_size": "{name} 实际为 {got} 字节，但其表中声明为 {expected} 字节",
    "error.chunk_size": "{name} 的数据块实际为 {got} 字节，声明为 {expected} 字节",
    "error.read_cancelled": "读取已取消",
    "error.extraction_cancelled": "提取已取消",
    "error.export_cancelled": "导出已取消",
    "error.zgfx_incomplete": "ZGFX 不完整：已解压 {written} 字节，预期 {declared} 字节",
    "error.bank_truncated": "音频库 {name} 已截断",
    "error.mixed_obp": "混合了不同 OBP 包的成员",
    "error.obp_payload_excess": "OBP 数据区包含的数据多于其表",
    "error.obp_payload_extra": "OBP 数据区包含多余数据",
    "error.obp_payload_incomplete": "OBP 数据区不完整：{done} / {total} 字节",
    "error.no_zlib_streams": "未找到有效的 zlib 流",
    "error.not_enough_space": "空间不足：预计需要 {required}，可用 {free}",
    # Errores de lectura binaria.
    "error.binary_range": "{label} 中的范围无效",
    "error.binary_whence": "whence 无效",
    "error.binary_offset": "{label} 中的偏移超出范围：0x{target:x} / 0x{size:x}",
    "error.binary_read_range": "{label} 中的读取超出范围",
    "error.binary_truncated": "{label} 已截断",
    "error.binary_length_bytes": "不支持的长度",
    "error.binary_string": "{label} 中的字符串大得可疑：{length}",
    # Errores de manifest.bin.
    "error.manifest_version": "无法识别的 manifest 版本：{version}",
    "error.manifest_paths": "路径数量无效：{value}",
    "error.manifest_packs": "包数量无效：{value}",
    "error.manifest_assets": "资源数量无效：{value}",
    "error.manifest_index": "manifest 中有超出范围的索引",
    "error.manifest_offsets": "{name} 的偏移无效",
    # Errores de OBPK.
    "error.obp_outside": "OBP 段超出文件范围",
    "error.obp_magic": "该段不以 OBPK 开头",
    "error.obp_header_offsets": "OBP 头部的偏移无效",
    "error.obp_table_size": "OBP 头部与其表的大小不符",
    "error.obp_counts": "OBP 组或文件的数量无效",
    "error.obp_no_files": "OBP 表未声明任何文件",
    "error.obp_metadata": "OBP 元数据块容纳不下大小表",
    "error.obp_group": "OBP 组的元素过多",
    "error.obp_group_total": "OBP 表声明了 {files} 个文件，但其各组共有 {grouped} 个",
    "error.obp_name": "某个 OBP 名称超出了其表的末尾",
    "error.obp_variant": "不支持的 OBP 变体：{variant}",
    "error.obp_payload_size": "OBP 数据区大小超出范围",
    "error.obp_sum": "OBP 表合计 {total} 字节，但数据区声明为 {declared} 字节",
    "error.obp_first_chunk": "第一个 OBP 数据块的起始位置与头部所示不符",
    "error.obp_chunk_order": "OBP 数据块的偏移不是递增的",
    "error.obp_last_chunk": "最后一个 OBP 数据块超出了该段",
    "error.obp_chunk_declared": "OBP 数据块 {index} 声明的大小无效",
    # Errores de zlib.
    "error.zlib_range": "zlib 范围超出文件",
    "error.zlib_incomplete": "0x{offset:x} 处的 zlib 流不完整",
    "error.zlib_size": "0x{offset:x} 处的 zlib 大小异常：{got}（预期 {expected}）",
    # Errores de SoundBank.
    "error.bnk_not_bank": "{name} 不是 Wwise SoundBank",
    "error.bnk_section": "区段 {tag!r} 超出了音频库 {name} 的范围",
    "error.bnk_index": "{name} 的 DIDX 索引指向 DATA 之外",
    # Errores de DDS.
    "error.dds_signature": "该文件不以 DDS 签名开头",
    "error.dds_header_size": "DDS 头部大小异常",
    "error.dds_dimensions": "DDS 尺寸超出范围：{width}x{height}",
    "error.dds_dx10": "DX10 变体的 DDS（DXGI 格式 {dxgi}），不受支持",
    "error.dds_compression": "不支持的 DDS 压缩格式：{name}",
    "error.dds_bits": "每像素 {bits} 位的未压缩 DDS，不受支持",
    "error.dds_truncated": "DDS 已截断：需要 {needed} 字节，实际只有 {available} 字节",
    "error.dds_no_alpha": "该纹理没有 Alpha 通道",
    # Errores de BOD (.o3d, .bmat).
    "error.bod_signature": "该文件不以 BOD 签名开头",
    "error.bod_root": "BOD 树不以对象开头",
    "error.bod_trailing": "BOD 树末尾还有 {count} 字节未读取",
    "error.bod_strings": "BOD 树定义了 {found} 个字符串，但其头部声明为 {declared} 个",
    "error.bod_truncated": "BOD 树在 0x{offset:x} 处截断",
    "error.bod_count": "0x{offset:x} 处的 BOD 计数不合理：{count}",
    "error.bod_string_ref": "0x{offset:x} 处引用的 BOD 字符串 {index} 尚不存在",
    "error.bod_string_flag": "0x{offset:x} 处有未知的 BOD 字符串标记 0x{flag:02x}",
    "error.bod_depth": "BOD 树在 0x{offset:x} 处嵌套过深",
    "error.bod_object_flag": "0x{offset:x} 处有未知的 BOD 对象标记 0x{flag:02x}",
    "error.bod_container_flag": "0x{offset:x} 处有未知的 BOD 容器标记 0x{flag:02x}",
    "error.bod_type": "0x{offset:x} 处有未知的 BOD 值类型 0x{kind:02x}",
    # Errores de modelos .2.
    "error.model_header": "模型头部不一致",
    "error.model_header_end": "模型头部的结束位置与其几何数据的起始位置不符",
    "error.model_vertex_format": "不支持的顶点格式 {format}（不读取 maps 中的模型）",
    "error.model_material_range": "材质 {name} 指向其子网格之外",
    "error.model_block": "几何数据块 {index} 与其头部不符",
    "error.model_index_width": "{width} 字节的索引，不受支持",
    "error.model_index_range": "子网格 {index} 中有超出其顶点范围的索引",
    "error.model_bone_range": "子网格 {index} 有顶点绑定到其骨骼表之外的骨骼",
    "error.model_bind": "骨骼 {name} 的绑定姿势无法求逆",
    "error.model_truncated": "模型在 0x{offset:x} 处截断",
    "error.model_name": "模型中 0x{offset:x} 处的名称不以其标记开头",
    "error.object_without_meshes": "{name} 在其包中没有可绘制的网格（{count} 个位于其他包中）",
    # Errores de OpenGL.
    "error.gl_platform": "3D 查看器需要 Windows",
    "error.gl_library": "无法加载 OpenGL 库：{error}",
    "error.gl_pixel_format": "该窗口没有支持 OpenGL 的像素格式（{error}）",
    "error.gl_context": "无法创建 OpenGL 上下文（{error}）",
    # Línea de órdenes.
    "cli.description": "Darksiders II Deathinitive Edition 提取工具",
    "cli.lang_help": "界面语言",
    "cli.scan_help": "显示清单",
    "cli.members_help": "显示 OBP 包的内部内容",
    "cli.members_filter_help": "包名称中包含的文本",
    "cli.extract_help": "提取资源",
    "cli.archive_help": "容器名称，例如 media.upak",
    "cli.filter_help": "路径中包含的文本",
    "cli.inner_filter_help": "只提取包含此文本的内部成员",
    "cli.raw_help": "不解压 OBP 段",
    "cli.skip_space_help": "不检查可用空间直接提取（空间预估偏保守）",
    "cli.glb_help": "将模型和对象导出为 GLB，包含骨架和纹理",
    "cli.glb_filter_help": "包路径中包含的文本",
    "cli.glb_inner_help": "只导出名称中包含此文本的 .2 和 .o3d",
    "cli.scale_help": "游戏单位乘以的数字（默认为 1）",
    "cli.side_help": "纹理的最大边长，单位为像素（默认为 {side}）",
    "cli.bad_scale": "缩放比例必须是大于 0 的数字",
    "cli.no_models": "没有与筛选条件匹配的 .2 或 .o3d",
    "cli.glb_none": "没有模型能够导出（{count} 个失败）",
    "cli.no_package": "没有与筛选条件匹配的包",
    "cli.no_entry": "没有与筛选条件匹配的条目",
    "cli.no_inner": "没有与 --inner-filter 匹配的内部资源",
    "cli.space_hint": "{error}。添加 --skip-space-check 可强制提取",
    "cli.done": "完成：{count} 个文件",
}
