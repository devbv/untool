#!/usr/bin/env python3
"""
LuaMachine uasset/umap 도구

uasset 파일에서 Lua 스크립트를 추출/수정하고, umap에 새 스크립트를 등록합니다.

사용법:
  # uasset 작업
  python luamachine_uasset.py extract [directory]  # Lua 코드만 추출
  python luamachine_uasset.py split [directory]    # Header/Lua 분리
  python luamachine_uasset.py repack X.uasset Y.lua  # Lua를 uasset에 패킹

  # uasset 생성
  python luamachine_uasset.py create NewScript.lua   # 새 uasset 생성

  # umap 작업
  python luamachine_uasset.py list-umap map.umap   # umap의 Lua 스크립트 목록
  python luamachine_uasset.py register map.umap NewScript.uasset  # umap에 등록
  python luamachine_uasset.py unregister map.umap ScriptName  # umap에서 제거

참조:
  - https://github.com/ay27/uasset-parser-py
  - https://github.com/blueprintue/uasset-reader-js
  - https://github.com/rdeioris/LuaMachine
"""

import os
import struct
from pathlib import Path
from typing import Optional, Tuple, List, NamedTuple


# =============================================================================
# 상수
# =============================================================================

PACKAGE_FILE_TAG = 0x9E2A83C1
PACKAGE_FILE_TAG_SWAPPED = 0xC1832A9E

# UE4/UE5 버전 상수
VER_UE4_NON_OUTER_PACKAGE_IMPORT = 516
VER_UE5_OPTIONAL_RESOURCES = 1005


# =============================================================================
# 데이터 구조
# =============================================================================

class FPackageFileSummary(NamedTuple):
    """uasset 헤더 요약 정보"""
    tag: int
    legacy_file_version: int
    legacy_ue3_version: int
    file_version_ue4: int
    file_version_ue5: int
    total_header_size: int
    name_count: int
    name_offset: int
    export_count: int
    export_offset: int


class FObjectExport(NamedTuple):
    """Export 테이블 항목"""
    class_index: int
    super_index: int
    template_index: int
    outer_index: int
    object_name_index: int
    object_flags: int
    serial_size: int
    serial_offset: int


# =============================================================================
# 바이너리 리더
# =============================================================================

class UassetReader:
    """uasset 바이너리 리더"""

    def __init__(self, data: bytes):
        self.data = data
        self.pos = 0

    def seek(self, pos: int):
        self.pos = pos

    def tell(self) -> int:
        return self.pos

    def read(self, size: int) -> bytes:
        result = self.data[self.pos:self.pos + size]
        self.pos += size
        return result

    def read_int32(self) -> int:
        return struct.unpack('<i', self.read(4))[0]

    def read_uint32(self) -> int:
        return struct.unpack('<I', self.read(4))[0]

    def read_int64(self) -> int:
        return struct.unpack('<q', self.read(8))[0]

    def read_uint64(self) -> int:
        return struct.unpack('<Q', self.read(8))[0]

    def read_uint16(self) -> int:
        return struct.unpack('<H', self.read(2))[0]

    def read_bool(self) -> bool:
        return self.read_int32() != 0

    def read_fstring(self) -> str:
        """
        FString 읽기
        - 길이가 양수: UTF-8
        - 길이가 음수: UTF-16 LE (절대값 = 문자 수)
        """
        length = self.read_int32()

        if length == 0:
            return ""
        elif length > 0:
            data = self.read(length)
            return data.rstrip(b'\x00').decode('utf-8', errors='ignore')
        else:
            char_count = abs(length)
            byte_count = char_count * 2
            data = self.read(byte_count)
            return data.decode('utf-16-le', errors='ignore').rstrip('\x00')

    def read_guid(self) -> bytes:
        return self.read(16)

    def skip(self, size: int):
        self.pos += size


# =============================================================================
# 파싱 함수
# =============================================================================

def parse_summary(reader: UassetReader) -> Optional[FPackageFileSummary]:
    """FPackageFileSummary 파싱"""
    reader.seek(0)

    tag = reader.read_uint32()
    if tag not in (PACKAGE_FILE_TAG, PACKAGE_FILE_TAG_SWAPPED):
        return None

    legacy_file_version = reader.read_int32()
    if legacy_file_version >= 0:
        return None

    legacy_ue3_version = 0
    if legacy_file_version != -4:
        legacy_ue3_version = reader.read_int32()

    file_version_ue4 = reader.read_int32()

    file_version_ue5 = 0
    if legacy_file_version <= -8:
        file_version_ue5 = reader.read_int32()

    reader.read_int32()  # FileVersionLicenseeUE4

    if legacy_file_version <= -2:
        custom_version_count = reader.read_int32()
        reader.skip(custom_version_count * 20)

    total_header_size = reader.read_int32()

    reader.read_fstring()  # FolderName
    reader.read_uint32()   # PackageFlags

    name_count = reader.read_int32()
    name_offset = reader.read_int32()

    if file_version_ue5 >= 1002:
        reader.read_int32()
        reader.read_int32()

    if file_version_ue4 >= 459:
        reader.read_fstring()

    if file_version_ue4 >= 415:
        reader.read_int32()
        reader.read_int32()

    export_count = reader.read_int32()
    export_offset = reader.read_int32()

    return FPackageFileSummary(
        tag=tag,
        legacy_file_version=legacy_file_version,
        legacy_ue3_version=legacy_ue3_version,
        file_version_ue4=file_version_ue4,
        file_version_ue5=file_version_ue5,
        total_header_size=total_header_size,
        name_count=name_count,
        name_offset=name_offset,
        export_count=export_count,
        export_offset=export_offset
    )


def parse_name_table(reader: UassetReader, summary: FPackageFileSummary) -> List[str]:
    """Name 테이블 파싱"""
    reader.seek(summary.name_offset)

    names = []
    for _ in range(summary.name_count):
        name = reader.read_fstring()
        reader.read_uint16()
        reader.read_uint16()
        names.append(name)

    return names


def parse_export_table(reader: UassetReader, summary: FPackageFileSummary) -> List[FObjectExport]:
    """Export 테이블 파싱"""
    reader.seek(summary.export_offset)

    exports = []
    for _ in range(summary.export_count):
        class_index = reader.read_int32()
        super_index = reader.read_int32()

        template_index = 0
        if summary.file_version_ue4 >= 509:
            template_index = reader.read_int32()

        outer_index = reader.read_int32()
        object_name_index = reader.read_int32()
        reader.read_int32()
        object_flags = reader.read_uint32()

        if summary.file_version_ue4 >= 511:
            serial_size = reader.read_int64()
            serial_offset = reader.read_int64()
        else:
            serial_size = reader.read_int32()
            serial_offset = reader.read_int32()

        reader.read_int32()
        reader.read_int32()
        reader.read_int32()

        if summary.file_version_ue5 < 1003:
            reader.read_guid()

        if summary.file_version_ue5 >= 1004:
            reader.read_int32()

        reader.read_uint32()

        if summary.file_version_ue4 >= 365:
            reader.read_int32()

        if summary.file_version_ue4 >= 485:
            reader.read_int32()

        if summary.file_version_ue5 >= 1005:
            reader.read_int32()

        if summary.file_version_ue4 >= 507:
            reader.read_int32()
            reader.read_int32()
            reader.read_int32()
            reader.read_int32()
            reader.read_int32()

        exports.append(FObjectExport(
            class_index=class_index,
            super_index=super_index,
            template_index=template_index,
            outer_index=outer_index,
            object_name_index=object_name_index,
            object_flags=object_flags,
            serial_size=serial_size,
            serial_offset=serial_offset
        ))

    return exports


def find_lua_code_in_export_data(reader: UassetReader, export: FObjectExport) -> Optional[Tuple[str, str, int]]:
    """
    Export 데이터에서 Lua 코드 찾기

    FTextHistory_Base 직렬화 구조:
      1. Namespace (FString) - 보통 빈 문자열 (길이 0)
      2. Key (FString) - 32자리 hex GUID + null (길이 33)
      3. SourceString (FString) - 실제 Lua 코드

    Returns:
        (lua_code, encoding, lua_offset_in_export) 또는 None
    """
    if export.serial_size <= 0:
        return None

    reader.seek(export.serial_offset)
    data = reader.read(export.serial_size)

    HEX_CHARS = b'0123456789ABCDEFabcdef'

    # FTextHistory_Base 패턴 검색:
    # [Namespace 길이(4)] + [Namespace 데이터] + [Key 길이=33(4)] + [32자리 hex + null(33)] + [SourceString]
    for i in range(len(data) - 50):
        # Namespace 길이 읽기
        ns_len = struct.unpack('<i', data[i:i+4])[0]
        if ns_len < 0:
            continue

        # Key 시작 위치
        key_offset = i + 4 + ns_len
        if key_offset + 4 > len(data):
            continue

        # Key 길이 읽기 (33이어야 함: 32자리 hex + null)
        key_len = struct.unpack('<i', data[key_offset:key_offset+4])[0]
        if key_len != 33:
            continue

        # Key 데이터 위치
        key_data_offset = key_offset + 4
        if key_data_offset + 32 > len(data):
            continue

        # Key가 32자리 hex인지 확인
        potential_key = data[key_data_offset:key_data_offset+32]
        if not all(c in HEX_CHARS for c in potential_key):
            continue

        # SourceString (Lua 코드) 시작 위치
        lua_offset = key_data_offset + 33  # 32자리 hex + null
        if lua_offset + 4 > len(data):
            continue

        lua_len = struct.unpack('<i', data[lua_offset:lua_offset+4])[0]

        if lua_len > 0:
            if lua_offset + 4 + lua_len > len(data):
                continue
            lua_bytes = data[lua_offset+4:lua_offset+4+lua_len]
            lua_code = lua_bytes.rstrip(b'\x00').decode('utf-8', errors='ignore')
            # Lua 코드인지 간단히 검증 (최소 길이, 유효한 문자)
            if len(lua_code) > 0:
                return (lua_code, 'utf-8', export.serial_offset + lua_offset)

        elif lua_len < 0:
            char_count = abs(lua_len)
            byte_count = char_count * 2
            if lua_offset + 4 + byte_count > len(data):
                continue
            lua_bytes = data[lua_offset+4:lua_offset+4+byte_count]
            lua_code = lua_bytes.decode('utf-16-le', errors='ignore').rstrip('\x00')
            if len(lua_code) > 0:
                return (lua_code, 'utf-16-le', export.serial_offset + lua_offset)

    return None


# =============================================================================
# 메인 API
# =============================================================================

def parse_uasset(file_path: str) -> Optional[dict]:
    """
    uasset 파일을 파싱합니다.

    Returns:
        {
            'summary': FPackageFileSummary,
            'names': List[str],
            'exports': List[FObjectExport],
            'lua_code': str,
            'lua_encoding': str,
            'lua_offset': int,
            'object_name': str,
        } 또는 None
    """
    with open(file_path, 'rb') as f:
        data = f.read()

    if b'/Script/LuaMachine' not in data:
        return None

    reader = UassetReader(data)

    summary = parse_summary(reader)
    if summary is None:
        return None

    names = parse_name_table(reader, summary)
    exports = parse_export_table(reader, summary)

    for export in exports:
        result = find_lua_code_in_export_data(reader, export)
        if result:
            lua_code, encoding, lua_offset = result

            object_name = ""
            if 0 <= export.object_name_index < len(names):
                object_name = names[export.object_name_index]

            return {
                'summary': summary,
                'names': names,
                'exports': exports,
                'lua_code': lua_code,
                'lua_encoding': encoding,
                'lua_offset': lua_offset,
                'object_name': object_name,
                'data': data,
            }

    return None


def extract_lua(file_path: str) -> Optional[Tuple[str, str, dict]]:
    """
    Lua 코드만 추출합니다.

    Returns:
        (lua_code, encoding, metadata) 또는 None
    """
    result = parse_uasset(file_path)
    if result is None:
        return None

    metadata = {
        'object_name': result['object_name'],
        'header_size': result['summary'].total_header_size,
        'lua_offset': result['lua_offset'],
        'ue4_version': result['summary'].file_version_ue4,
        'ue5_version': result['summary'].file_version_ue5,
    }

    return (result['lua_code'], result['lua_encoding'], metadata)


def split_uasset(file_path: str, output_dir: str = None) -> Optional[dict]:
    """
    uasset 파일을 Header와 Lua 본문으로 분리합니다.

    Returns:
        {
            'header_file': str,
            'lua_file': str,
            'meta_file': str,
            'header_size': int,
            'lua_encoding': str,
            'lua_length': int,
            'object_name': str,
        }
    """
    result = parse_uasset(file_path)
    if result is None:
        return None

    filename = Path(file_path).stem

    if output_dir is None:
        output_dir = os.path.join(os.path.dirname(file_path), 'split_output')

    os.makedirs(output_dir, exist_ok=True)

    summary = result['summary']
    data = result['data']

    # Header 저장
    header_file = os.path.join(output_dir, f"{filename}.header")
    with open(header_file, 'wb') as f:
        f.write(data[:summary.total_header_size])

    # Lua 코드 저장
    lua_file = os.path.join(output_dir, f"{filename}.lua")
    with open(lua_file, 'w', encoding='utf-8') as f:
        f.write(result['lua_code'])

    # 메타데이터 저장
    meta_file = os.path.join(output_dir, f"{filename}.meta")
    with open(meta_file, 'w', encoding='utf-8') as f:
        f.write(f"original_file={os.path.basename(file_path)}\n")
        f.write(f"object_name={result['object_name']}\n")
        f.write(f"header_size={summary.total_header_size}\n")
        f.write(f"lua_offset={result['lua_offset']}\n")
        f.write(f"lua_encoding={result['lua_encoding']}\n")
        f.write(f"ue4_version={summary.file_version_ue4}\n")
        f.write(f"ue5_version={summary.file_version_ue5}\n")
        f.write(f"total_file_size={len(data)}\n")

    return {
        'header_file': header_file,
        'lua_file': lua_file,
        'meta_file': meta_file,
        'header_size': summary.total_header_size,
        'lua_encoding': result['lua_encoding'],
        'lua_length': len(result['lua_code']),
        'object_name': result['object_name'],
    }


# =============================================================================
# umap 파싱
# =============================================================================

class UmapSummary(NamedTuple):
    """umap 헤더 요약 정보"""
    tag: int
    legacy_file_version: int
    file_version_ue4: int
    file_version_ue5: int
    total_header_size: int
    folder_name: str
    package_flags: int
    name_count: int
    name_offset: int
    export_count: int
    export_offset: int
    import_count: int
    import_offset: int


class UmapImport(NamedTuple):
    """Import 테이블 항목"""
    class_package: str
    class_name: str
    outer_index: int
    object_name: str
    package_name: str
    import_optional: int
    file_offset: int  # 파일 내 위치


def parse_umap_summary(data: bytes) -> Optional[UmapSummary]:
    """umap FPackageFileSummary 파싱"""
    if len(data) < 100:
        return None

    tag = struct.unpack('<I', data[0:4])[0]
    if tag not in (PACKAGE_FILE_TAG, PACKAGE_FILE_TAG_SWAPPED):
        return None

    pos = 4
    legacy_file_version = struct.unpack('<i', data[pos:pos+4])[0]
    pos += 4

    if legacy_file_version >= 0:
        return None

    if legacy_file_version != -4:
        pos += 4  # LegacyUE3version

    file_version_ue4 = struct.unpack('<i', data[pos:pos+4])[0]
    pos += 4

    file_version_ue5 = 0
    if legacy_file_version <= -8:
        file_version_ue5 = struct.unpack('<i', data[pos:pos+4])[0]
        pos += 4

    pos += 4  # FileVersionLicenseeUE4

    if legacy_file_version <= -2:
        custom_version_count = struct.unpack('<i', data[pos:pos+4])[0]
        pos += 4 + custom_version_count * 20

    total_header_size = struct.unpack('<i', data[pos:pos+4])[0]
    pos += 4

    # FolderName (FString)
    folder_len = struct.unpack('<i', data[pos:pos+4])[0]
    pos += 4
    folder_name = ""
    if folder_len > 0:
        folder_name = data[pos:pos+folder_len].rstrip(b'\x00').decode('utf-8', errors='ignore')
        pos += folder_len
    elif folder_len < 0:
        char_count = abs(folder_len)
        folder_name = data[pos:pos+char_count*2].decode('utf-16-le', errors='ignore').rstrip('\x00')
        pos += char_count * 2

    package_flags = struct.unpack('<I', data[pos:pos+4])[0]
    pos += 4

    name_count = struct.unpack('<i', data[pos:pos+4])[0]
    pos += 4
    name_offset = struct.unpack('<i', data[pos:pos+4])[0]
    pos += 4

    # Soft Object Paths (UE5 >= 1002)
    if file_version_ue5 >= 1002:
        pos += 8

    # Gatherable Text (UE4 >= 459)
    if file_version_ue4 >= 459:
        gatherable_len = struct.unpack('<i', data[pos:pos+4])[0]
        pos += 4
        if gatherable_len > 0:
            pos += gatherable_len
        elif gatherable_len < 0:
            pos += abs(gatherable_len) * 2

    # Localization (UE4 >= 415)
    if file_version_ue4 >= 415:
        pos += 8

    export_count = struct.unpack('<i', data[pos:pos+4])[0]
    pos += 4
    export_offset = struct.unpack('<i', data[pos:pos+4])[0]
    pos += 4

    import_count = struct.unpack('<i', data[pos:pos+4])[0]
    pos += 4
    import_offset = struct.unpack('<i', data[pos:pos+4])[0]
    pos += 4

    return UmapSummary(
        tag=tag,
        legacy_file_version=legacy_file_version,
        file_version_ue4=file_version_ue4,
        file_version_ue5=file_version_ue5,
        total_header_size=total_header_size,
        folder_name=folder_name,
        package_flags=package_flags,
        name_count=name_count,
        name_offset=name_offset,
        export_count=export_count,
        export_offset=export_offset,
        import_count=import_count,
        import_offset=import_offset
    )


def parse_umap_names(data: bytes, summary: UmapSummary) -> List[str]:
    """umap Name 테이블 파싱"""
    names = []
    pos = summary.name_offset

    for _ in range(summary.name_count):
        # FString 읽기
        length = struct.unpack('<i', data[pos:pos+4])[0]
        pos += 4

        if length == 0:
            name = ""
        elif length > 0:
            name = data[pos:pos+length].rstrip(b'\x00').decode('utf-8', errors='ignore')
            pos += length
        else:
            char_count = abs(length)
            name = data[pos:pos+char_count*2].decode('utf-16-le', errors='ignore').rstrip('\x00')
            pos += char_count * 2

        pos += 4  # Hash (NonCasePreservingHash + CasePreservingHash)
        names.append(name)

    return names


def parse_umap_imports(data: bytes, summary: UmapSummary, names: List[str]) -> List[UmapImport]:
    """umap Import 테이블 파싱"""
    imports = []
    pos = summary.import_offset

    def read_fname(pos: int) -> Tuple[str, int]:
        idx = struct.unpack('<i', data[pos:pos+4])[0]
        num = struct.unpack('<i', data[pos+4:pos+8])[0]
        name = names[idx] if 0 <= idx < len(names) else f"<{idx}>"
        if num > 0:
            name = f"{name}_{num-1}"
        return name, pos + 8

    for _ in range(summary.import_count):
        start_pos = pos

        class_package, pos = read_fname(pos)
        class_name, pos = read_fname(pos)
        outer_index = struct.unpack('<i', data[pos:pos+4])[0]
        pos += 4
        object_name, pos = read_fname(pos)

        package_name = "None"
        if summary.file_version_ue4 >= VER_UE4_NON_OUTER_PACKAGE_IMPORT:
            package_name, pos = read_fname(pos)

        import_optional = 0
        if summary.file_version_ue5 >= VER_UE5_OPTIONAL_RESOURCES:
            import_optional = struct.unpack('<I', data[pos:pos+4])[0]
            pos += 4

        imports.append(UmapImport(
            class_package=class_package,
            class_name=class_name,
            outer_index=outer_index,
            object_name=object_name,
            package_name=package_name,
            import_optional=import_optional,
            file_offset=start_pos
        ))

    return imports


def get_lua_scripts_from_umap(umap_path: str) -> List[dict]:
    """umap에서 등록된 Lua 스크립트 목록 추출"""
    with open(umap_path, 'rb') as f:
        data = f.read()

    summary = parse_umap_summary(data)
    if summary is None:
        return []

    names = parse_umap_names(data, summary)
    imports = parse_umap_imports(data, summary, names)

    # LuaCode 타입 Import 찾기 (Class: /Script/LuaMachine.LuaCode)
    lua_scripts = []

    # 먼저 Package Import들을 매핑 (음수 인덱스 -> 경로)
    package_map = {}
    for i, imp in enumerate(imports):
        if imp.class_name == 'Package' and '/User/Lua/' in imp.object_name:
            package_map[-(i+1)] = imp.object_name

    # LuaCode Import 찾기
    for i, imp in enumerate(imports):
        if imp.class_package == '/Script/LuaMachine' and imp.class_name == 'LuaCode':
            package_path = package_map.get(imp.outer_index, "Unknown")
            lua_scripts.append({
                'name': imp.object_name,
                'package_path': package_path,
                'import_index': -(i+1),
                'outer_index': imp.outer_index,
                'file_offset': imp.file_offset
            })

    return lua_scripts


# =============================================================================
# umap 등록 (새 스크립트를 umap Import Table에 추가)
# =============================================================================

def find_umap_header_positions(data: bytes) -> dict:
    """umap 헤더 내 주요 필드 위치를 찾습니다."""
    pos = 0
    positions = {}

    # Tag
    pos += 4

    # LegacyFileVersion
    legacy = struct.unpack('<i', data[pos:pos+4])[0]
    pos += 4

    if legacy != -4:
        pos += 4  # LegacyUE3version

    ue4_ver = struct.unpack('<i', data[pos:pos+4])[0]
    pos += 4

    ue5_ver = 0
    if legacy <= -8:
        ue5_ver = struct.unpack('<i', data[pos:pos+4])[0]
        pos += 4

    pos += 4  # FileVersionLicenseeUE4

    if legacy <= -2:
        cv_count = struct.unpack('<i', data[pos:pos+4])[0]
        pos += 4 + cv_count * 20

    positions['total_header_size'] = pos
    pos += 4

    # FolderName skip
    positions['folder_name_len'] = pos
    folder_len = struct.unpack('<i', data[pos:pos+4])[0]
    pos += 4
    positions['folder_name_data'] = pos
    if folder_len > 0:
        pos += folder_len
    elif folder_len < 0:
        pos += abs(folder_len) * 2

    pos += 4  # PackageFlags

    positions['name_count'] = pos
    pos += 4
    positions['name_offset'] = pos
    pos += 4

    if ue5_ver >= 1002:
        pos += 8  # SoftObjectPaths

    if ue4_ver >= 459:
        g_len = struct.unpack('<i', data[pos:pos+4])[0]
        pos += 4
        if g_len > 0:
            pos += g_len
        elif g_len < 0:
            pos += abs(g_len) * 2

    if ue4_ver >= 415:
        pos += 8  # Localization

    positions['export_count'] = pos
    pos += 4
    positions['export_offset'] = pos
    pos += 4

    positions['import_count'] = pos
    pos += 4
    positions['import_offset'] = pos
    pos += 4

    positions['depends_offset'] = pos
    pos += 4

    if ue4_ver >= 384:
        pos += 4
        positions['soft_package_refs_offset'] = pos
        pos += 4

    if ue4_ver >= 510:
        positions['searchable_names_offset'] = pos
        pos += 4

    positions['thumbnail_offset'] = pos

    positions['ue4_ver'] = ue4_ver
    positions['ue5_ver'] = ue5_ver

    return positions


def register_script_to_umap(umap_path: str, script_name: str) -> dict:
    """
    umap에 새 Lua 스크립트를 등록합니다.

    새 스크립트 등록에 필요한 작업:
    1. Name Table에 /User/Lua/ScriptName 추가
    2. Import Table에 Package Import 추가
    3. Import Table에 LuaCode Import 추가
    4. ImportCount, 오프셋들 업데이트

    Args:
        umap_path: umap 파일 경로
        script_name: 등록할 스크립트 이름 (확장자 제외)

    Returns:
        {'success': bool, 'message': str}
    """
    with open(umap_path, 'rb') as f:
        data = bytearray(f.read())

    positions = find_umap_header_positions(bytes(data))
    ue4_ver = positions['ue4_ver']
    ue5_ver = positions['ue5_ver']

    # 현재 값들 읽기
    name_count = struct.unpack('<i', data[positions['name_count']:positions['name_count']+4])[0]
    name_offset = struct.unpack('<i', data[positions['name_offset']:positions['name_offset']+4])[0]
    import_count = struct.unpack('<i', data[positions['import_count']:positions['import_count']+4])[0]
    import_offset = struct.unpack('<i', data[positions['import_offset']:positions['import_offset']+4])[0]
    export_offset = struct.unpack('<i', data[positions['export_offset']:positions['export_offset']+4])[0]

    # Name Table 읽기
    names = []
    name_positions = []  # (start, end) for each name
    p = name_offset
    for _ in range(name_count):
        start = p
        length = struct.unpack('<i', data[p:p+4])[0]
        p += 4
        if length > 0:
            p += length
        elif length < 0:
            p += abs(length) * 2
        p += 4  # Hash
        name_positions.append((start, p))

    # Name 문자열 다시 읽기
    for start, end in name_positions:
        length = struct.unpack('<i', data[start:start+4])[0]
        if length > 0:
            name = data[start+4:start+4+length].rstrip(b'\x00').decode('utf-8', errors='ignore')
        elif length < 0:
            name = data[start+4:start+4+abs(length)*2].decode('utf-16-le', errors='ignore').rstrip('\x00')
        else:
            name = ''
        names.append(name)

    name_table_end = name_positions[-1][1] if name_positions else name_offset

    # 이미 등록되어 있는지 확인
    package_path = f'/User/Lua/{script_name}'
    if package_path in names:
        return {'success': False, 'message': f'{script_name} is already registered in umap'}

    # 필요한 Name 인덱스 찾기
    def find_or_add_name(name_str: str) -> int:
        if name_str in names:
            return names.index(name_str)
        return -1  # 새로 추가 필요

    idx_core_uobject = find_or_add_name('/Script/CoreUObject')
    idx_package = find_or_add_name('Package')
    idx_luamachine = find_or_add_name('/Script/LuaMachine')
    idx_luacode = find_or_add_name('LuaCode')
    idx_none = find_or_add_name('None')

    if any(i == -1 for i in [idx_core_uobject, idx_package, idx_luamachine, idx_luacode, idx_none]):
        return {'success': False, 'message': 'Required name entries not found in umap'}

    # 새 Name 추가: /User/Lua/ScriptName
    new_name_entry = encode_name_entry(package_path)
    new_name_idx = name_count

    # Name Table 끝에 새 이름 삽입
    before_name_end = data[:name_table_end]
    after_name_end = data[name_table_end:]
    data = bytearray(before_name_end) + new_name_entry + after_name_end

    name_delta = len(new_name_entry)

    # Name Count 업데이트
    struct.pack_into('<i', data, positions['name_count'], name_count + 1)

    # Import/Export 오프셋 업데이트
    struct.pack_into('<i', data, positions['import_offset'], import_offset + name_delta)
    struct.pack_into('<i', data, positions['export_offset'], export_offset + name_delta)

    # DependsOffset 등 다른 오프셋들도 업데이트
    for key in ['depends_offset', 'soft_package_refs_offset', 'searchable_names_offset', 'thumbnail_offset']:
        if key in positions:
            old_val = struct.unpack('<i', data[positions[key]:positions[key]+4])[0]
            if old_val > 0:
                struct.pack_into('<i', data, positions[key], old_val + name_delta)

    # TotalHeaderSize 업데이트
    old_ths = struct.unpack('<i', data[positions['total_header_size']:positions['total_header_size']+4])[0]
    struct.pack_into('<i', data, positions['total_header_size'], old_ths + name_delta)

    # Import Table에 2개 항목 추가
    # Import 엔트리 크기: 40 bytes (UE4 >= 516, UE5 >= 1005)
    # FName = 8 bytes (index 4 + number 4)
    # Import = ClassPackage(8) + ClassName(8) + OuterIndex(4) + ObjectName(8) + PackageName(8) + Optional(4) = 40

    new_import_offset = import_offset + name_delta
    new_export_offset = export_offset + name_delta

    # 새 Import들을 Import Table 끝에 추가 (Export Table 직전)
    # Package Import
    package_import = bytearray(40)
    struct.pack_into('<i', package_import, 0, idx_core_uobject)  # ClassPackage index
    struct.pack_into('<i', package_import, 4, 0)  # ClassPackage number
    struct.pack_into('<i', package_import, 8, idx_package)  # ClassName index
    struct.pack_into('<i', package_import, 12, 0)  # ClassName number
    struct.pack_into('<i', package_import, 16, 0)  # OuterIndex (0 for package)
    struct.pack_into('<i', package_import, 20, new_name_idx)  # ObjectName index
    struct.pack_into('<i', package_import, 24, 0)  # ObjectName number
    struct.pack_into('<i', package_import, 28, idx_none)  # PackageName index
    struct.pack_into('<i', package_import, 32, 0)  # PackageName number
    struct.pack_into('<I', package_import, 36, 0)  # bImportOptional

    # LuaCode Import
    # OuterIndex = -(import_count + 1) (새로 추가된 Package Import를 참조)
    luacode_import = bytearray(40)
    struct.pack_into('<i', luacode_import, 0, idx_luamachine)  # ClassPackage index
    struct.pack_into('<i', luacode_import, 4, 0)
    struct.pack_into('<i', luacode_import, 8, idx_luacode)  # ClassName index
    struct.pack_into('<i', luacode_import, 12, 0)
    struct.pack_into('<i', luacode_import, 16, -(import_count + 1))  # OuterIndex = 새 Package Import
    # ObjectName - script_name이 이미 Name Table에 있는지 확인
    idx_script_name = find_or_add_name(script_name)
    if idx_script_name == -1:
        # script_name도 Name Table에 추가 필요
        script_name_entry = encode_name_entry(script_name)
        # name_table_end + name_delta 위치에 추가
        insert_pos = name_table_end + name_delta
        before = data[:insert_pos]
        after = data[insert_pos:]
        data = bytearray(before) + script_name_entry + after

        name_delta2 = len(script_name_entry)

        # 카운트와 오프셋 다시 업데이트
        struct.pack_into('<i', data, positions['name_count'], name_count + 2)
        struct.pack_into('<i', data, positions['import_offset'], new_import_offset + name_delta2)
        struct.pack_into('<i', data, positions['export_offset'], new_export_offset + name_delta2)

        for key in ['depends_offset', 'soft_package_refs_offset', 'searchable_names_offset', 'thumbnail_offset']:
            if key in positions:
                old_val = struct.unpack('<i', data[positions[key]:positions[key]+4])[0]
                if old_val > name_table_end:
                    struct.pack_into('<i', data, positions[key], old_val + name_delta2)

        old_ths = struct.unpack('<i', data[positions['total_header_size']:positions['total_header_size']+4])[0]
        struct.pack_into('<i', data, positions['total_header_size'], old_ths + name_delta2)

        new_import_offset += name_delta2
        new_export_offset += name_delta2
        idx_script_name = name_count + 1  # 두번째로 추가된 name

    struct.pack_into('<i', luacode_import, 20, idx_script_name)  # ObjectName index
    struct.pack_into('<i', luacode_import, 24, 0)  # ObjectName number
    struct.pack_into('<i', luacode_import, 28, idx_none)  # PackageName index
    struct.pack_into('<i', luacode_import, 32, 0)
    struct.pack_into('<I', luacode_import, 36, 0)  # bImportOptional

    # Import Table 끝 (Export Table 시작 직전)에 삽입
    import_insert_pos = new_export_offset
    before = data[:import_insert_pos]
    after = data[import_insert_pos:]
    data = bytearray(before) + package_import + luacode_import + after

    import_delta = 80  # 2 imports * 40 bytes

    # ImportCount 업데이트
    struct.pack_into('<i', data, positions['import_count'], import_count + 2)

    # ExportOffset 업데이트
    struct.pack_into('<i', data, positions['export_offset'], new_export_offset + import_delta)

    # 다른 오프셋들도 업데이트
    for key in ['depends_offset', 'soft_package_refs_offset', 'searchable_names_offset', 'thumbnail_offset']:
        if key in positions:
            old_val = struct.unpack('<i', data[positions[key]:positions[key]+4])[0]
            if old_val >= new_export_offset:
                struct.pack_into('<i', data, positions[key], old_val + import_delta)

    # TotalHeaderSize 업데이트
    old_ths = struct.unpack('<i', data[positions['total_header_size']:positions['total_header_size']+4])[0]
    struct.pack_into('<i', data, positions['total_header_size'], old_ths + import_delta)

    # 파일 저장
    with open(umap_path, 'wb') as f:
        f.write(data)

    return {'success': True, 'message': f'Registered {script_name} to umap'}


def unregister_script_from_umap(umap_path: str, script_name: str) -> dict:
    """
    umap에서 Lua 스크립트를 제거합니다.

    제거 작업:
    1. Import Table에서 Package Import와 LuaCode Import 제거
    2. Name Table은 그대로 유지 (다른 곳에서 참조할 수 있으므로)
    3. ImportCount, 오프셋들 업데이트

    Args:
        umap_path: umap 파일 경로
        script_name: 제거할 스크립트 이름 (확장자 제외)

    Returns:
        {'success': bool, 'message': str}
    """
    with open(umap_path, 'rb') as f:
        data = bytearray(f.read())

    positions = find_umap_header_positions(bytes(data))

    # 현재 값들 읽기
    name_count = struct.unpack('<i', data[positions['name_count']:positions['name_count']+4])[0]
    name_offset = struct.unpack('<i', data[positions['name_offset']:positions['name_offset']+4])[0]
    import_count = struct.unpack('<i', data[positions['import_count']:positions['import_count']+4])[0]
    import_offset = struct.unpack('<i', data[positions['import_offset']:positions['import_offset']+4])[0]
    export_offset = struct.unpack('<i', data[positions['export_offset']:positions['export_offset']+4])[0]

    # Name Table 읽기
    names = []
    p = name_offset
    for _ in range(name_count):
        length = struct.unpack('<i', data[p:p+4])[0]
        p += 4
        if length > 0:
            name = data[p:p+length].rstrip(b'\x00').decode('utf-8', errors='ignore')
            p += length
        elif length < 0:
            name = data[p:p+abs(length)*2].decode('utf-16-le', errors='ignore').rstrip('\x00')
            p += abs(length) * 2
        else:
            name = ''
        p += 4  # Hash
        names.append(name)

    # 스크립트가 등록되어 있는지 확인
    package_path = f'/User/Lua/{script_name}'
    if package_path not in names:
        return {'success': False, 'message': f'{script_name} is not registered in umap'}

    package_path_idx = names.index(package_path)

    # Import Table 읽기 및 제거할 Import 찾기
    imports_to_remove = []  # (index, offset, size)
    p = import_offset
    for i in range(import_count):
        entry_start = p
        # ClassPackage (8) + ClassName (8) + OuterIndex (4) + ObjectName (8) + PackageName (8) + Optional (4)
        obj_name_idx = struct.unpack('<i', data[p + 20:p + 24])[0]
        outer_idx = struct.unpack('<i', data[p + 16:p + 20])[0]
        p += 40

        # Package import: ObjectName이 /User/Lua/ScriptName
        if obj_name_idx == package_path_idx:
            imports_to_remove.append((i, entry_start, 40))
        # LuaCode import: OuterIndex가 Package import를 가리킴
        elif outer_idx < 0 and len(imports_to_remove) > 0:
            # OuterIndex가 방금 찾은 Package import를 가리키는지 확인
            pkg_import_idx = imports_to_remove[-1][0]
            if outer_idx == -(pkg_import_idx + 1):
                imports_to_remove.append((i, entry_start, 40))

    if len(imports_to_remove) != 2:
        return {'success': False, 'message': f'Expected 2 imports for {script_name}, found {len(imports_to_remove)}'}

    # 뒤에서부터 제거 (오프셋 변경 방지)
    imports_to_remove.sort(key=lambda x: x[1], reverse=True)
    total_removed = 0
    for _, offset, size in imports_to_remove:
        data = data[:offset] + data[offset + size:]
        total_removed += size

    # ImportCount 업데이트
    struct.pack_into('<i', data, positions['import_count'], import_count - 2)

    # ExportOffset 업데이트
    struct.pack_into('<i', data, positions['export_offset'], export_offset - total_removed)

    # 다른 오프셋들 업데이트
    for key in ['depends_offset', 'soft_package_refs_offset', 'searchable_names_offset', 'thumbnail_offset']:
        if key in positions:
            old_val = struct.unpack('<i', data[positions[key]:positions[key]+4])[0]
            if old_val >= import_offset:
                struct.pack_into('<i', data, positions[key], old_val - total_removed)

    # TotalHeaderSize 업데이트
    old_ths = struct.unpack('<i', data[positions['total_header_size']:positions['total_header_size']+4])[0]
    struct.pack_into('<i', data, positions['total_header_size'], old_ths - total_removed)

    # 파일 저장
    with open(umap_path, 'wb') as f:
        f.write(data)

    return {'success': True, 'message': f'Unregistered {script_name} from umap'}


# =============================================================================
# uasset 생성 (처음부터) - 템플릿 없이 바이너리 직접 구성
# =============================================================================

# 고정 상수 (LocalScript_3.uasset 기준)
_UASSET_TAG = 0x9E2A83C1
_LEGACY_FILE_VERSION = -8
_LEGACY_UE3_VERSION = 864
_FILE_VERSION_UE4 = 522
_FILE_VERSION_UE5 = 1009
_PACKAGE_FLAGS = 0x00040000

# CustomVersions (3개, 각 20 bytes = GUID 16 + Version 4)
_CUSTOM_VERSIONS = [
    (bytes.fromhex('A1962E1CEA3644E225B0696CC37F4E01'), 1),
    (bytes.fromhex('DD75E5292746A3E076D2109DEADC2C23'), 17),
    (bytes.fromhex('ED68B0E4E94294F40BDA31A241BB462E'), 40),
]


def _generate_guid() -> bytes:
    """랜덤 16바이트 GUID 생성"""
    import random
    return bytes(random.randint(0, 255) for _ in range(16))


def _generate_guid_string() -> str:
    """랜덤 32자리 hex GUID 문자열 생성"""
    import random
    return ''.join(f'{random.randint(0, 255):02X}' for _ in range(16))


def create_luacode_uasset(script_name: str, lua_code: str, output_path: str) -> dict:
    """
    템플릿 없이 처음부터 LuaCode uasset을 생성합니다.

    Args:
        script_name: 스크립트 이름 (확장자 제외)
        lua_code: Lua 소스 코드
        output_path: 출력 파일 경로

    Returns:
        {'success': bool, 'message': str}
    """
    # ==========================================================================
    # 1. Name Table 구성 (16개 고정)
    # ==========================================================================
    folder_name = f"/User/Lua/{script_name}"

    names = [
        "AssetImportData",       # 0
        "Code",                  # 1
        "None",                  # 2
        "ObjectProperty",        # 3
        "PackageLocalizationNamespace",  # 4
        "TextProperty",          # 5
        "/Script/CoreUObject",   # 6
        "/Script/Engine",        # 7
        "/Script/LuaMachine",    # 8
        folder_name,             # 9 - 동적
        "Class",                 # 10
        script_name,             # 11 - 동적
        "LuaCode",               # 12
        "MetaData",              # 13
        "Package",               # 14
        "PackageMetaData",       # 15
    ]

    # Name Table 바이너리 생성 (FNameEntry = FString + Hash)
    name_table_data = bytearray()
    for name in names:
        name_table_data += encode_name_entry(name)

    # ==========================================================================
    # 2. Import Table 구성 (6개 고정, 각 40 bytes)
    # ==========================================================================
    # Import 구조: ClassPackage(8) + ClassName(8) + OuterIndex(4) + ObjectName(8) + PackageName(8) + Optional(4)

    def make_import(class_pkg_idx, class_name_idx, outer_idx, obj_name_idx, pkg_name_idx=2):
        """Import 엔트리 생성 (40 bytes)"""
        entry = bytearray(40)
        struct.pack_into('<i', entry, 0, class_pkg_idx)   # ClassPackage index
        struct.pack_into('<i', entry, 4, 0)              # ClassPackage number
        struct.pack_into('<i', entry, 8, class_name_idx) # ClassName index
        struct.pack_into('<i', entry, 12, 0)             # ClassName number
        struct.pack_into('<i', entry, 16, outer_idx)     # OuterIndex
        struct.pack_into('<i', entry, 20, obj_name_idx)  # ObjectName index
        struct.pack_into('<i', entry, 24, 0)             # ObjectName number
        struct.pack_into('<i', entry, 28, pkg_name_idx)  # PackageName index (None)
        struct.pack_into('<i', entry, 32, 0)             # PackageName number
        struct.pack_into('<I', entry, 36, 0)             # bImportOptional
        return entry

    import_table_data = bytearray()
    # [0] MetaData class (outer: -4 = /Script/CoreUObject)
    import_table_data += make_import(6, 10, -4, 13)
    # [1] AssetImportData class (outer: -5 = /Script/Engine)
    import_table_data += make_import(6, 10, -5, 0)
    # [2] LuaCode class (outer: -6 = /Script/LuaMachine)
    import_table_data += make_import(6, 10, -6, 12)
    # [3] Package /Script/CoreUObject
    import_table_data += make_import(6, 14, 0, 6)
    # [4] Package /Script/Engine
    import_table_data += make_import(6, 14, 0, 7)
    # [5] Package /Script/LuaMachine
    import_table_data += make_import(6, 14, 0, 8)

    # ==========================================================================
    # 3. Export Data 구성
    # ==========================================================================

    # Export[0]: AssetImportData (19 bytes 고정)
    export0_data = bytes.fromhex('030000005b5d00020000000000000000000000')

    # Export[1]: LuaCode (동적 크기)
    export1_data = _build_luacode_export_data(lua_code)

    # Export[2]: PackageMetaData (65 bytes, GUID 동적)
    localization_guid = _generate_guid_string()
    export2_data = _build_metadata_export_data(localization_guid)

    # ==========================================================================
    # 4. Export Table 구성 (3개, 각 96 bytes)
    # ==========================================================================

    # 오프셋 계산을 위해 헤더 크기 먼저 계산
    # (나중에 정확한 값으로 업데이트)

    # ==========================================================================
    # 5. 헤더 구성
    # ==========================================================================

    # GUID 생성
    file_guid = _generate_guid()
    persistent_guid = _generate_guid()
    localization_id = _generate_guid_string()

    # 섹션 크기
    name_count = 16
    import_count = 6
    export_count = 3

    # FolderName FString
    folder_name_bytes = folder_name.encode('utf-8') + b'\x00'
    folder_name_fstring = struct.pack('<i', len(folder_name_bytes)) + folder_name_bytes

    # LocalizationId FString
    localization_id_bytes = localization_id.encode('utf-8') + b'\x00'
    localization_id_fstring = struct.pack('<i', len(localization_id_bytes)) + localization_id_bytes

    # GatherableTextData 생성 (Lua 코드 포함)
    gatherable_data = _build_gatherable_text_data(lua_code)

    # ==========================================================================
    # 간소화: 실제 바이너리 조립
    # ==========================================================================

    # 전체 구조 한번에 조립
    output = bytearray()

    # --- FPackageFileSummary ---
    output += struct.pack('<I', _UASSET_TAG)
    output += struct.pack('<i', _LEGACY_FILE_VERSION)
    output += struct.pack('<i', _LEGACY_UE3_VERSION)
    output += struct.pack('<i', _FILE_VERSION_UE4)
    output += struct.pack('<i', _FILE_VERSION_UE5)
    output += struct.pack('<i', 0)  # FileVersionLicenseeUE4
    output += struct.pack('<i', 3)  # CustomVersionCount
    for guid, version in _CUSTOM_VERSIONS:
        output += guid
        output += struct.pack('<i', version)

    # TotalHeaderSize placeholder (나중에 업데이트)
    total_header_size_pos = len(output)
    output += struct.pack('<i', 0)

    # FolderName
    output += folder_name_fstring

    # PackageFlags
    output += struct.pack('<I', _PACKAGE_FLAGS)

    # NameCount, NameOffset placeholder
    output += struct.pack('<i', name_count)
    name_offset_pos = len(output)
    output += struct.pack('<i', 0)

    # SoftObjectPathsCount, SoftObjectPathsOffset
    output += struct.pack('<i', 0)
    soft_obj_paths_offset_pos = len(output)
    output += struct.pack('<i', 0)

    # LocalizationId
    output += localization_id_fstring

    # GatherableTextDataCount, GatherableTextDataOffset
    output += struct.pack('<i', 1)
    gatherable_offset_pos = len(output)
    output += struct.pack('<i', 0)

    # ExportCount, ExportOffset
    output += struct.pack('<i', export_count)
    export_offset_pos = len(output)
    output += struct.pack('<i', 0)

    # ImportCount, ImportOffset
    output += struct.pack('<i', import_count)
    import_offset_pos = len(output)
    output += struct.pack('<i', 0)

    # DependsOffset
    depends_offset_pos = len(output)
    output += struct.pack('<i', 0)

    # SoftPackageReferencesCount, SoftPackageReferencesOffset
    output += struct.pack('<i', 0)
    soft_pkg_refs_offset_pos = len(output)
    output += struct.pack('<i', 0)

    # SearchableNamesOffset
    searchable_offset_pos = len(output)
    output += struct.pack('<i', 0)

    # ThumbnailTableOffset
    output += struct.pack('<i', 0)

    # GUID
    output += file_guid

    # PersistentGuid
    output += persistent_guid

    # GenerationCount + Generations
    output += struct.pack('<i', 1)
    output += struct.pack('<i', export_count)  # ExportCount
    output += struct.pack('<i', name_count)    # NameCount

    # SavedByEngineVersion (0.0.0, CL=0, branch="")
    output += struct.pack('<HHH', 0, 0, 0)
    output += struct.pack('<I', 0)
    output += struct.pack('<i', 0)  # Branch length = 0

    # CompatibleWithEngineVersion
    output += struct.pack('<HHH', 0, 0, 0)
    output += struct.pack('<I', 0)
    output += struct.pack('<i', 0)

    # CompressionFlags
    output += struct.pack('<I', 0)

    # CompressedChunksCount
    output += struct.pack('<i', 0)

    # PackageSource (random hash)
    import random
    output += struct.pack('<I', random.randint(0, 0xFFFFFFFF))

    # AdditionalPackagesToCookCount
    output += struct.pack('<i', 0)

    # AssetRegistryDataOffset placeholder
    asset_registry_offset_pos = len(output)
    output += struct.pack('<i', 0)

    # BulkDataStartOffset placeholder
    bulk_data_offset_pos = len(output)
    output += struct.pack('<q', 0)

    # WorldTileInfoDataOffset
    output += struct.pack('<i', 0)

    # ChunkIDCount
    output += struct.pack('<i', 0)

    # PreloadDependencyCount, PreloadDependencyOffset
    output += struct.pack('<i', -1)
    preload_dep_offset_pos = len(output)
    output += struct.pack('<i', 0)

    # NamesReferencedFromExportDataCount
    output += struct.pack('<i', 6)

    # PayloadTocOffset placeholder
    payload_toc_offset_pos = len(output)
    output += struct.pack('<i', 0)

    # DataResourceOffset
    output += struct.pack('<i', 0)

    # 추가 12바이트 (실제 파일에서 확인)
    output += struct.pack('<i', 0)
    output += struct.pack('<i', 0)
    output += struct.pack('<i', 0)

    # --- Name Table ---
    name_offset_actual = len(output)
    struct.pack_into('<i', output, name_offset_pos, name_offset_actual)
    output += name_table_data

    # --- GatherableTextData ---
    gatherable_offset_actual = len(output)
    struct.pack_into('<i', output, gatherable_offset_pos, gatherable_offset_actual)
    struct.pack_into('<i', output, soft_obj_paths_offset_pos, gatherable_offset_actual)
    output += gatherable_data

    # --- Import Table ---
    import_offset_actual = len(output)
    struct.pack_into('<i', output, import_offset_pos, import_offset_actual)
    output += import_table_data

    # --- Export Table ---
    export_offset_actual = len(output)
    struct.pack_into('<i', output, export_offset_pos, export_offset_actual)

    # Export entries (각 96 bytes)
    # TotalHeaderSize 및 SerialOffset 계산을 위한 임시 값
    # Export Table 끝 + Depends + SoftRefs + SearchableNames + AssetRegistry = TotalHeaderSize

    # 먼저 Export Table 뒤의 데이터 크기 계산
    # DependsOffset 데이터: 3 exports * 4 bytes (count=0) = 12 bytes
    depends_data = struct.pack('<i', 0) * 3

    # SoftPackageReferences: count=0 -> 0 bytes (offset만 존재)
    # SearchableNames: 같은 offset 사용
    # AssetRegistry: TArray<...>
    asset_registry_data = _build_asset_registry_data(script_name)

    depends_offset_actual = export_offset_actual + (export_count * 96)
    soft_refs_offset_actual = depends_offset_actual + len(depends_data)
    searchable_offset_actual = soft_refs_offset_actual
    asset_registry_offset_actual = soft_refs_offset_actual

    # TotalHeaderSize = AssetRegistry 끝
    total_header_size = asset_registry_offset_actual + len(asset_registry_data)

    # Export[0] SerialOffset = TotalHeaderSize
    export0_offset = total_header_size
    export0_size = len(export0_data)

    # Export[1] SerialOffset
    export1_offset = export0_offset + export0_size
    export1_size = len(export1_data)

    # Export[2] SerialOffset
    export2_offset = export1_offset + export1_size
    export2_size = len(export2_data)

    # BulkDataStartOffset = 파일 끝
    bulk_data_offset = export2_offset + export2_size

    # PayloadTocOffset = BulkDataStartOffset + 4 (실제 파일 기준)
    payload_toc_offset = bulk_data_offset + 4

    # Export Table 생성
    export_table_data = bytearray()

    # Export[0]: AssetImportData
    export_table_data += _build_export_entry(
        class_index=-2, super_index=0, template_index=0, outer_index=2,
        obj_name_idx=0, obj_name_num=0, obj_flags=0x00000000,
        serial_size=export0_size, serial_offset=export0_offset,
        not_always_loaded=1, is_asset=0
    )

    # Export[1]: LuaCode (main asset)
    export_table_data += _build_export_entry(
        class_index=-3, super_index=0, template_index=0, outer_index=0,
        obj_name_idx=11, obj_name_num=4, obj_flags=0x00000003,
        serial_size=export1_size, serial_offset=export1_offset,
        not_always_loaded=1, is_asset=1
    )

    # Export[2]: PackageMetaData
    export_table_data += _build_export_entry(
        class_index=-1, super_index=0, template_index=0, outer_index=0,
        obj_name_idx=15, obj_name_num=0, obj_flags=0x00000002,
        serial_size=export2_size, serial_offset=export2_offset,
        not_for_client=1, not_for_server=1,
        not_always_loaded=0, is_asset=0
    )

    output += export_table_data

    # --- Depends Data ---
    struct.pack_into('<i', output, depends_offset_pos, depends_offset_actual)
    output += depends_data

    # --- SoftPackageRefs, SearchableNames ---
    struct.pack_into('<i', output, soft_pkg_refs_offset_pos, soft_refs_offset_actual)
    struct.pack_into('<i', output, searchable_offset_pos, searchable_offset_actual)

    # --- AssetRegistry ---
    struct.pack_into('<i', output, asset_registry_offset_pos, asset_registry_offset_actual)
    output += asset_registry_data

    # TotalHeaderSize 업데이트
    struct.pack_into('<i', output, total_header_size_pos, total_header_size)

    # PreloadDependencyOffset
    struct.pack_into('<i', output, preload_dep_offset_pos, total_header_size)

    # BulkDataStartOffset
    struct.pack_into('<q', output, bulk_data_offset_pos, bulk_data_offset)

    # PayloadTocOffset
    struct.pack_into('<i', output, payload_toc_offset_pos, payload_toc_offset)

    # --- Export Data ---
    output += export0_data
    output += export1_data
    output += export2_data

    # --- Payload Toc (4 bytes padding) ---
    output += struct.pack('<I', 0)

    # 파일 저장
    with open(output_path, 'wb') as f:
        f.write(output)

    return {'success': True, 'message': f'Created {output_path}'}


def _build_export_entry(
    class_index: int, super_index: int, template_index: int, outer_index: int,
    obj_name_idx: int, obj_name_num: int, obj_flags: int,
    serial_size: int, serial_offset: int,
    forced_export: int = 0, not_for_client: int = 0, not_for_server: int = 0,
    is_inherited: int = 0, package_flags: int = 0,
    not_always_loaded: int = 0, is_asset: int = 0, gen_public_hash: int = 0
) -> bytes:
    """Export Table 엔트리 생성 (96 bytes)"""
    entry = bytearray(96)
    pos = 0

    struct.pack_into('<i', entry, pos, class_index); pos += 4
    struct.pack_into('<i', entry, pos, super_index); pos += 4
    struct.pack_into('<i', entry, pos, template_index); pos += 4
    struct.pack_into('<i', entry, pos, outer_index); pos += 4
    struct.pack_into('<i', entry, pos, obj_name_idx); pos += 4
    struct.pack_into('<i', entry, pos, obj_name_num); pos += 4
    struct.pack_into('<I', entry, pos, obj_flags); pos += 4
    struct.pack_into('<q', entry, pos, serial_size); pos += 8
    struct.pack_into('<q', entry, pos, serial_offset); pos += 8
    struct.pack_into('<i', entry, pos, forced_export); pos += 4
    struct.pack_into('<i', entry, pos, not_for_client); pos += 4
    struct.pack_into('<i', entry, pos, not_for_server); pos += 4
    struct.pack_into('<i', entry, pos, is_inherited); pos += 4
    struct.pack_into('<I', entry, pos, package_flags); pos += 4
    struct.pack_into('<i', entry, pos, not_always_loaded); pos += 4
    struct.pack_into('<i', entry, pos, is_asset); pos += 4
    struct.pack_into('<i', entry, pos, gen_public_hash); pos += 4
    struct.pack_into('<i', entry, pos, -1); pos += 4  # FirstExportDependency
    struct.pack_into('<i', entry, pos, 0); pos += 4   # SerializationBeforeSerDeps
    struct.pack_into('<i', entry, pos, 0); pos += 4   # CreateBeforeSerDeps
    struct.pack_into('<i', entry, pos, 0); pos += 4   # SerializationBeforeCreate
    struct.pack_into('<i', entry, pos, 0); pos += 4   # CreateBeforeCreateDeps

    return bytes(entry)


def _build_luacode_export_data(lua_code: str) -> bytes:
    """
    LuaCode Export 데이터 생성

    구조:
    [0-15]   UObject header (16 bytes)
    [16-...]  FText "Code" 직렬화
    [...]     추가 41 bytes
    """
    output = bytearray()

    # UObject header (16 bytes, 고정)
    output += struct.pack('<i', 1)   # bFilterEditorOnly?
    output += struct.pack('<i', 0)
    output += struct.pack('<q', 5)   # Unknown int64

    # FText 직렬화
    guid_key = _generate_guid_string()
    lua_bytes = lua_code.encode('utf-8') + b'\x00'
    lua_len = len(lua_bytes)

    # FText 내부 크기 계산
    # Flags(4) + Unknown(4) + Flags2(4) + HistoryType(1) + Namespace(4) + Key(4+33) + Source(4+lua_len)
    ftext_inner_size = 4 + 4 + 1 + 4 + (4 + 33) + (4 + lua_len)

    # FText size marker
    output += struct.pack('<i', ftext_inner_size)
    output += struct.pack('<i', 0)   # Unknown
    output += struct.pack('<I', 0)   # Flags
    output += struct.pack('<BB', 0, 0)  # 2 unknown bytes
    output += struct.pack('<B', 1)   # HistoryType = 1 (Base)
    output += struct.pack('<i', 0)   # Namespace length = 0
    output += struct.pack('<i', 33)  # Key length = 33 (GUID + null)
    output += (guid_key.encode('utf-8') + b'\x00')  # Key
    output += struct.pack('<i', lua_len)  # SourceString length
    output += lua_bytes  # Lua code

    # 추가 41 bytes (구조 불명확, 0으로 패딩)
    # 실제 파일에서 복사한 패턴
    output += bytes.fromhex('0000000000000000030000000000000004000000000000000001000000020000000000000000000000')
    output += b'\x00'  # 1 byte padding to make 41

    return bytes(output)


def _build_metadata_export_data(localization_guid: str) -> bytes:
    """PackageMetaData Export 데이터 생성 (65 bytes)"""
    output = bytearray()

    # 고정 헤더
    output += struct.pack('<i', 2)   # ?
    output += struct.pack('<q', 0)   # ?
    output += struct.pack('<i', 0)   # ?
    output += struct.pack('<i', 1)   # ?
    output += struct.pack('<i', 4)   # ?
    output += struct.pack('<i', 0)   # ?
    output += struct.pack('<i', 33)  # GUID string length
    output += (localization_guid.encode('utf-8') + b'\x00')  # GUID string (33 bytes)

    return bytes(output)


def _build_gatherable_text_data(lua_code: str) -> bytes:
    """
    GatherableTextData 생성
    실제 파일에서는 Lua 코드가 여기에도 저장됨
    """
    output = bytearray()

    # TArray<FGatherableTextData> 구조
    # 간단히 Lua 코드만 포함하는 형태로 구성

    # 실제 LocalScript_3의 GatherableTextData 구조를 분석해서 복제
    # 628 bytes

    # 간소화: 빈 배열로 처리하고 실제 텍스트는 Export Data에서만 처리
    # Count = 0
    output += struct.pack('<i', 0)
    output += struct.pack('<i', 0)

    # Lua 코드 FString
    lua_bytes = lua_code.encode('utf-8') + b'\x00'
    output += lua_bytes

    return bytes(output)


def _build_asset_registry_data(script_name: str) -> bytes:
    """AssetRegistry 데이터 생성"""
    output = bytearray()

    # TArray<FAssetData> 형태
    # 실제 LocalScript_3의 AssetRegistry 구조 기반

    # Count
    output += struct.pack('<i', 1)  # 1 asset

    # FAssetData
    # ObjectPath (FString)
    obj_path = f"{script_name}"
    obj_path_bytes = obj_path.encode('utf-8') + b'\x00'
    output += struct.pack('<i', len(obj_path_bytes))
    output += obj_path_bytes

    # PackagePath (FString)
    pkg_path = f"/Script/LuaMachine.LuaCode"
    pkg_path_bytes = pkg_path.encode('utf-8') + b'\x00'
    output += struct.pack('<i', len(pkg_path_bytes))
    output += pkg_path_bytes

    # 추가 필드들 (Tag-Value pairs)
    output += struct.pack('<i', 2)  # Tag count

    # AssetImportData tag
    tag1_name = b'AssetImportData\x00'
    tag1_value = b'[]\x00'
    output += struct.pack('<i', len(tag1_name))
    output += tag1_name
    output += struct.pack('<i', len(tag1_value))
    output += tag1_value

    # NativeClass tag
    tag2_name = b'NativeClass\x00'
    tag2_value = f"/Script/CoreUObject.Class'/Script/LuaMachine.LuaCode'\x00".encode('utf-8')
    output += struct.pack('<i', len(tag2_name))
    output += tag2_name
    output += struct.pack('<i', len(tag2_value))
    output += tag2_value

    return bytes(output)


def encode_name_entry(name: str) -> bytes:
    """Name Table 엔트리 인코딩 (FString + Hash)"""
    encoded = name.encode('utf-8') + b'\x00'
    length = len(encoded)
    # Hash는 0으로 설정 (UE가 무시함)
    return struct.pack('<i', length) + encoded + struct.pack('<HH', 0, 0)


def find_header_offset_positions(data: bytes) -> dict:
    """
    헤더 내 주요 오프셋 필드의 위치를 찾습니다.

    Returns:
        {
            'total_header_size': int,
            'name_offset': int,
            'soft_object_paths_offset': int,
            'localization_offset': int,
            'export_offset': int,
            'import_offset': int,
            'depends_offset': int,
            ...
        }
    """
    pos = 0
    positions = {}

    # Tag
    pos += 4

    # LegacyFileVersion
    legacy_file_version = struct.unpack('<i', data[pos:pos+4])[0]
    pos += 4

    # LegacyUE3Version
    if legacy_file_version != -4:
        pos += 4

    # FileVersionUE4
    file_version_ue4 = struct.unpack('<i', data[pos:pos+4])[0]
    pos += 4

    # FileVersionUE5
    file_version_ue5 = 0
    if legacy_file_version <= -8:
        file_version_ue5 = struct.unpack('<i', data[pos:pos+4])[0]
        pos += 4

    # FileVersionLicenseeUE4
    pos += 4

    # CustomVersions
    if legacy_file_version <= -2:
        custom_count = struct.unpack('<i', data[pos:pos+4])[0]
        pos += 4 + custom_count * 20

    # TotalHeaderSize
    positions['total_header_size'] = pos
    total_header_size = struct.unpack('<i', data[pos:pos+4])[0]
    pos += 4

    # FolderName (FString)
    positions['folder_name_len'] = pos
    folder_len = struct.unpack('<i', data[pos:pos+4])[0]
    pos += 4
    positions['folder_name_data'] = pos
    if folder_len > 0:
        pos += folder_len
    elif folder_len < 0:
        pos += abs(folder_len) * 2

    # PackageFlags
    pos += 4

    # NameCount, NameOffset
    positions['name_count'] = pos
    pos += 4
    positions['name_offset'] = pos
    pos += 4

    # SoftObjectPaths (UE5 >= 1002)
    if file_version_ue5 >= 1002:
        pos += 4  # count
        positions['soft_object_paths_offset'] = pos
        pos += 4

    # GatherableTextData (UE4 >= 459)
    if file_version_ue4 >= 459:
        gatherable_len = struct.unpack('<i', data[pos:pos+4])[0]
        pos += 4
        if gatherable_len > 0:
            pos += gatherable_len
        elif gatherable_len < 0:
            pos += abs(gatherable_len) * 2

    # Localization (UE4 >= 415)
    if file_version_ue4 >= 415:
        pos += 4  # count
        positions['localization_offset'] = pos
        pos += 4

    # ExportCount, ExportOffset
    pos += 4
    positions['export_offset'] = pos
    pos += 4

    # ImportCount, ImportOffset
    pos += 4
    positions['import_offset'] = pos
    pos += 4

    # DependsOffset
    positions['depends_offset'] = pos
    pos += 4

    # 더 많은 오프셋들...
    # SoftPackageReferences (UE4 >= 384)
    if file_version_ue4 >= 384:
        pos += 4  # count
        positions['soft_package_refs_offset'] = pos
        pos += 4

    # SearchableNames (UE4 >= 510)
    if file_version_ue4 >= 510:
        positions['searchable_names_offset'] = pos
        pos += 4

    # ThumbnailTableOffset
    positions['thumbnail_offset'] = pos

    return positions

# =============================================================================
# Repack (Serialize)
# =============================================================================

def find_export_table_positions(data: bytes, summary: FPackageFileSummary, exports: List[FObjectExport]) -> List[dict]:
    """
    Header 내 Export Table에서 각 export의 serial_size/serial_offset 위치를 찾습니다.

    Returns:
        [{'serial_size_pos': int, 'serial_offset_pos': int}, ...]
    """
    positions = []

    for exp in exports:
        found = False
        for i in range(summary.export_offset, summary.total_header_size - 16):
            size_val = struct.unpack('<q', data[i:i+8])[0]
            offset_val = struct.unpack('<q', data[i+8:i+16])[0]

            if size_val == exp.serial_size and offset_val == exp.serial_offset:
                positions.append({
                    'serial_size_pos': i,
                    'serial_offset_pos': i + 8
                })
                found = True
                break

        if not found:
            raise ValueError(f"Export entry not found: size={exp.serial_size}, offset={exp.serial_offset}")

    return positions


def encode_fstring(text: str, encoding: str) -> bytes:
    """
    문자열을 FString 형식(length prefix + data + null)으로 인코딩합니다.
    """
    if encoding == 'utf-8':
        encoded = text.encode('utf-8') + b'\x00'
        length = len(encoded)
        return struct.pack('<i', length) + encoded
    elif encoding == 'utf-16-le':
        encoded = text.encode('utf-16-le') + b'\x00\x00'
        char_count = len(text) + 1  # null 포함
        length = -char_count  # 음수 = UTF-16
        return struct.pack('<i', length) + encoded
    else:
        raise ValueError(f"Unsupported encoding: {encoding}")


def repack_uasset(original_path: str, new_lua_code: str, output_path: str) -> dict:
    """
    uasset 파일의 Lua 코드를 교체하여 새 파일을 생성합니다.

    Args:
        original_path: 원본 uasset 파일 경로
        new_lua_code: 새 Lua 코드
        output_path: 출력 파일 경로

    Returns:
        {
            'success': bool,
            'original_lua_size': int,
            'new_lua_size': int,
            'size_delta': int,
        }
    """
    # 원본 파싱
    parsed = parse_uasset(original_path)
    if parsed is None:
        raise ValueError("Failed to parse original uasset")

    data = bytearray(parsed['data'])
    summary = parsed['summary']
    exports = parsed['exports']
    encoding = parsed['lua_encoding']
    lua_offset = parsed['lua_offset']

    # Export Table 위치 찾기
    export_positions = find_export_table_positions(bytes(data), summary, exports)

    # Lua가 있는 Export 찾기 (Export 1)
    lua_export_idx = None
    for i, exp in enumerate(exports):
        if exp.serial_offset <= lua_offset < exp.serial_offset + exp.serial_size:
            lua_export_idx = i
            break

    if lua_export_idx is None:
        raise ValueError("Could not find export containing Lua code")

    lua_export = exports[lua_export_idx]

    # 기존 Lua FString 크기 계산
    old_lua_len = struct.unpack('<i', data[lua_offset:lua_offset+4])[0]
    if old_lua_len > 0:
        old_fstring_size = 4 + old_lua_len  # length prefix + utf-8 data
    else:
        old_fstring_size = 4 + abs(old_lua_len) * 2  # length prefix + utf-16 data

    # 새 Lua FString 생성
    new_fstring = encode_fstring(new_lua_code, encoding)
    new_fstring_size = len(new_fstring)

    # 크기 차이
    size_delta = new_fstring_size - old_fstring_size

    # 파일 재조립
    # 1. Lua FString 이전 부분
    before_lua = data[:lua_offset]

    # 2. Lua FString 이후 부분 (Export 데이터 끝까지)
    after_lua_start = lua_offset + old_fstring_size
    after_lua = data[after_lua_start:]

    # 3. 새 데이터 조립
    new_data = bytearray(before_lua) + new_fstring + after_lua

    # 4. Export Table 업데이트 (크기가 변경된 경우)
    if size_delta != 0:
        # Export 1 (Lua 포함)의 serial_size 업데이트
        pos = export_positions[lua_export_idx]
        new_serial_size = lua_export.serial_size + size_delta
        struct.pack_into('<q', new_data, pos['serial_size_pos'], new_serial_size)

        # 이후 Export들의 serial_offset 업데이트
        for i in range(lua_export_idx + 1, len(exports)):
            pos = export_positions[i]
            old_offset = exports[i].serial_offset
            new_offset = old_offset + size_delta
            struct.pack_into('<q', new_data, pos['serial_offset_pos'], new_offset)

    # 파일 저장
    with open(output_path, 'wb') as f:
        f.write(new_data)

    return {
        'success': True,
        'original_lua_size': old_fstring_size,
        'new_lua_size': new_fstring_size,
        'size_delta': size_delta,
    }


# =============================================================================
# CLI
# =============================================================================

def cmd_extract(path: str, output_dir: str = None, with_header: bool = False):
    """디렉토리 또는 특정 파일에서 Lua 추출"""
    path_obj = Path(path)

    # 단일 파일인지 디렉토리인지 판단
    if path_obj.is_file():
        uasset_files = [path_obj]
        if output_dir is None:
            output_dir = str(path_obj.parent)
    else:
        uasset_files = list(path_obj.glob('*.uasset'))
        if output_dir is None:
            output_dir = os.path.join(path, 'extracted_lua')

    os.makedirs(output_dir, exist_ok=True)

    print(f"Found {len(uasset_files)} .uasset files")
    print("-" * 60)

    success_count = 0
    for uasset_path in uasset_files:
        parsed = parse_uasset(str(uasset_path))

        if parsed:
            lua_code = parsed['lua_code']
            encoding = parsed['lua_encoding']
            summary = parsed['summary']

            # Lua 파일 저장
            lua_name = uasset_path.stem + '.lua'
            lua_path = os.path.join(output_dir, lua_name)
            with open(lua_path, 'w', encoding='utf-8') as f:
                f.write(lua_code)

            success_count += 1
            print(f"✓ {uasset_path.name}")
            print(f"  Object: {parsed['object_name']}")
            print(f"  Encoding: {encoding}")
            print(f"  UE Version: UE4={summary.file_version_ue4}, UE5={summary.file_version_ue5}")
            print(f"  → {lua_name} ({len(lua_code)} chars)")

            # Header 파일 저장 (옵션)
            if with_header:
                header_name = uasset_path.stem + '.header'
                header_path = os.path.join(output_dir, header_name)
                with open(header_path, 'wb') as f:
                    f.write(parsed['data'][:summary.total_header_size])
                print(f"  → {header_name} ({summary.total_header_size} bytes)")
        else:
            print(f"✗ {uasset_path.name} - Not a LuaMachine asset")

    print("-" * 60)
    print(f"Successfully extracted: {success_count}/{len(uasset_files)} files")
    print(f"Output directory: {output_dir}")


def cmd_split(directory: str, output_dir: str = None):
    """디렉토리의 모든 uasset을 Header/Lua로 분리"""
    if output_dir is None:
        output_dir = os.path.join(directory, 'split_output')

    uasset_files = list(Path(directory).glob('*.uasset'))

    print(f"Found {len(uasset_files)} .uasset files")
    print("=" * 60)

    success_count = 0
    for uasset_path in uasset_files:
        result = split_uasset(str(uasset_path), output_dir)

        if result:
            success_count += 1
            print(f"✓ {uasset_path.name}")
            print(f"  Object: {result['object_name']}")
            print(f"  Header: {result['header_size']} bytes → {Path(result['header_file']).name}")
            print(f"  Lua ({result['lua_encoding']}): {result['lua_length']} chars → {Path(result['lua_file']).name}")
            print()
        else:
            print(f"✗ {uasset_path.name} - Not a LuaMachine asset")
            print()

    print("=" * 60)
    print(f"Successfully processed: {success_count}/{len(uasset_files)} files")
    print(f"Output directory: {output_dir}")


def cmd_repack(uasset_path: str, lua_path: str, output_path: str = None):
    """Lua 파일을 uasset에 다시 패킹"""
    if output_path is None:
        stem = Path(uasset_path).stem
        output_path = str(Path(uasset_path).parent / f"{stem}_repacked.uasset")

    # Lua 코드 읽기
    with open(lua_path, 'r', encoding='utf-8') as f:
        new_lua_code = f.read()

    print(f"Repacking: {uasset_path}")
    print(f"Lua source: {lua_path}")
    print("-" * 60)

    result = repack_uasset(uasset_path, new_lua_code, output_path)

    print(f"✓ Original Lua size: {result['original_lua_size']} bytes")
    print(f"✓ New Lua size: {result['new_lua_size']} bytes")
    print(f"✓ Size delta: {result['size_delta']:+d} bytes")
    print(f"✓ Output: {output_path}")

    # 검증
    print("-" * 60)
    print("Verifying...")
    reparsed = parse_uasset(output_path)
    if reparsed and reparsed['lua_code'] == new_lua_code:
        print("✓ Verification passed!")
    else:
        print("✗ Verification failed!")


def cmd_list_umap(umap_path: str):
    """umap에 등록된 Lua 스크립트 목록 출력"""
    print(f"Analyzing: {umap_path}")
    print("=" * 60)

    scripts = get_lua_scripts_from_umap(umap_path)

    if not scripts:
        print("No Lua scripts found in this umap.")
        return

    print(f"Found {len(scripts)} Lua script(s):\n")

    for i, script in enumerate(scripts, 1):
        print(f"  [{i}] {script['name']}")
        print(f"      Package: {script['package_path']}")
        print(f"      Import Index: {script['import_index']}")
        print()

    print("=" * 60)
    print(f"Total: {len(scripts)} script(s)")


def cmd_create(lua_path: str, output_path: str = None):
    """새 uasset 생성 (템플릿 없이 처음부터 생성)"""
    lua_file = Path(lua_path)

    if not lua_file.exists():
        print(f"✗ Lua file not found: {lua_path}")
        return

    # Lua 코드 읽기
    with open(lua_path, 'r', encoding='utf-8') as f:
        lua_code = f.read()

    # 출력 경로 결정 (기본: Lua/ 폴더)
    new_name = lua_file.stem
    if output_path is None:
        script_dir = os.path.dirname(os.path.abspath(__file__))
        output_path = os.path.join(script_dir, "Lua", f"{new_name}.uasset")

    print(f"Creating new uasset:")
    print(f"  Lua source: {lua_path}")
    print(f"  Script name: {new_name}")
    print(f"  Output: {output_path}")
    print("-" * 60)

    result = create_luacode_uasset(new_name, lua_code, output_path)

    if result['success']:
        print(f"✓ {result['message']}")

        # 검증
        print("-" * 60)
        print("Verifying...")
        reparsed = parse_uasset(output_path)
        if reparsed and reparsed['lua_code'] == lua_code:
            print("✓ Verification passed!")
        else:
            print("✗ Verification failed!")
            return

        # umap에 자동 등록
        print("-" * 60)
        print("Registering to umap...")
        script_dir = os.path.dirname(os.path.abspath(__file__))
        umap_path = os.path.join(script_dir, "LAVAVA.umap")

        if os.path.exists(umap_path):
            reg_result = register_script_to_umap(umap_path, new_name)
            if reg_result['success']:
                print(f"✓ {reg_result['message']}")
            else:
                print(f"✗ Registration failed: {reg_result['message']}")
        else:
            print(f"⚠ umap not found: {umap_path}")
            print("  Script created but not registered to umap")
    else:
        print(f"✗ {result['message']}")


def cmd_delete(script_name: str, force: bool = False):
    """Lua 폴더에서 uasset 파일 삭제"""
    script_dir = os.path.dirname(os.path.abspath(__file__))
    lua_folder = os.path.join(script_dir, "Lua")

    # 확장자 처리
    if script_name.endswith('.uasset'):
        script_name = script_name[:-7]

    uasset_path = os.path.join(lua_folder, f"{script_name}.uasset")

    if not os.path.exists(uasset_path):
        print(f"✗ File not found: {uasset_path}")
        return

    # 파일 정보 표시
    parsed = parse_uasset(uasset_path)
    if parsed:
        print(f"Script: {script_name}")
        print(f"  Path: {uasset_path}")
        print(f"  Lua code length: {len(parsed['lua_code'])} chars")
        print("-" * 60)

    if not force:
        confirm = input("Delete this file? (y/N): ").strip().lower()
        if confirm != 'y':
            print("Cancelled.")
            return

    os.remove(uasset_path)
    print(f"✓ Deleted: {uasset_path}")


def cmd_list(umap_path: str = None):
    """umap 기준으로 Lua 스크립트 상태 출력 (umap이 기준)"""
    script_dir = os.path.dirname(os.path.abspath(__file__))
    lua_folder = os.path.join(script_dir, "Lua")

    # umap 경로 결정
    if umap_path is None:
        umap_path = os.path.join(script_dir, "LAVAVA.umap")

    if not os.path.exists(umap_path):
        print(f"✗ umap not found: {umap_path}")
        return

    # umap에서 등록된 스크립트 목록
    scripts = get_lua_scripts_from_umap(umap_path)
    umap_scripts = {s['name'] for s in scripts}

    # Lua 폴더의 파일 목록
    folder_files = set()
    if os.path.isdir(lua_folder):
        folder_files = {f[:-7] for f in os.listdir(lua_folder) if f.endswith('.uasset')}

    print(f"umap: {umap_path}")
    print(f"Lua folder: {lua_folder}")
    print("=" * 60)

    # umap 등록 스크립트 (기준)
    print(f"\n[umap 등록 스크립트] ({len(scripts)}개)")
    for i, script in enumerate(scripts, 1):
        name = script['name']
        uasset_path = os.path.join(lua_folder, f"{name}.uasset")

        if os.path.exists(uasset_path):
            parsed = parse_uasset(uasset_path)
            if parsed:
                lua_len = len(parsed['lua_code'])
                print(f"  [{i}] {name} ✓ ({lua_len} chars)")
            else:
                print(f"  [{i}] {name} ✗ (parse error)")
        else:
            print(f"  [{i}] {name} ✗ (uasset 없음)")

    # 폴더에만 있는 파일 (umap에 미등록)
    unregistered = folder_files - umap_scripts
    if unregistered:
        print(f"\n[umap 미등록] ({len(unregistered)}개)")
        for name in sorted(unregistered):
            print(f"  - {name} (등록 필요)")

    print("\n" + "=" * 60)
    print(f"umap 등록: {len(scripts)}개 | 폴더 파일: {len(folder_files)}개 | 미등록: {len(unregistered)}개")


def main():
    import argparse

    parser = argparse.ArgumentParser(
        description='LuaMachine uasset/umap 도구',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
예시:
  # uasset 작업
  python luamachine_uasset.py                      # 현재 디렉토리에서 Lua 추출
  python luamachine_uasset.py extract ./path       # 특정 디렉토리에서 추출
  python luamachine_uasset.py extract file.uasset  # 특정 파일에서 추출
  python luamachine_uasset.py extract --header     # Lua + Header 추출
  python luamachine_uasset.py split ./path         # Header/Lua/Meta 분리
  python luamachine_uasset.py repack X.uasset Y.lua  # Lua를 uasset에 패킹

  # uasset 생성/삭제
  python luamachine_uasset.py create NewScript.lua # 새 uasset 생성
  python luamachine_uasset.py delete ScriptName    # uasset 삭제
  python luamachine_uasset.py delete ScriptName -f # 확인 없이 삭제
  python luamachine_uasset.py list                 # Lua 폴더 스크립트 목록

  # umap 작업
  python luamachine_uasset.py list-umap map.umap   # umap의 Lua 스크립트 목록
'''
    )

    parser.add_argument('command', nargs='?', default='extract',
                        choices=['extract', 'split', 'repack', 'create', 'delete', 'list', 'list-umap'],
                        help='실행할 명령 (기본: extract)')
    parser.add_argument('path', nargs='?',
                        default=os.path.dirname(os.path.abspath(__file__)),
                        help='uasset/umap 파일 또는 디렉토리')
    parser.add_argument('lua_file', nargs='?',
                        help='repack시 사용할 Lua 파일')
    parser.add_argument('--header', action='store_true',
                        help='extract 시 header 파일도 함께 추출')
    parser.add_argument('-o', '--output', dest='output_dir',
                        help='출력 디렉토리 또는 출력 파일')
    parser.add_argument('-f', '--force', action='store_true',
                        help='delete시 확인 없이 삭제')

    args = parser.parse_args()

    if args.command == 'extract':
        cmd_extract(args.path, args.output_dir, args.header)
    elif args.command == 'split':
        cmd_split(args.path, args.output_dir)
    elif args.command == 'repack':
        if not args.lua_file:
            parser.error("repack 명령에는 lua_file이 필요합니다")
        cmd_repack(args.path, args.lua_file, args.output_dir)
    elif args.command == 'create':
        cmd_create(args.path, args.output_dir)
    elif args.command == 'delete':
        cmd_delete(args.path, args.force)
    elif args.command == 'list':
        cmd_list(args.path if args.path.endswith('.umap') else None)
    elif args.command == 'list-umap':
        cmd_list_umap(args.path)


if __name__ == '__main__':
    main()
