# LuaMachine uasset/umap 바이너리 구조 가이드

이 가이드는 UE5에서 LuaMachine 플러그인을 사용하는 Lua 스크립트(.uasset)와 맵 파일(.umap)의 바이너리 구조를 설명합니다.

**검증 파일**: `LAVAVA.umap`, `Lua/*.uasset`
**참조 구현**: `reference/pyUE4Parse/`, `reference/uasset-parser-py/`, `reference/LuaMachine/`

---

## 1. 개요

### 1.1 파일 관계
```
LAVAVA.umap (7.5MB)
├── Import Table
│   ├── Package: /User/Lua/CoreLoop
│   │   └── LuaCode: CoreLoop
│   ├── Package: /User/Lua/LAVAEvents
│   │   └── LuaCode: LAVAEvents
│   └── ... (총 9개 Lua 스크립트 참조)
│
Lua/
├── CoreLoop.uasset (실제 Lua 코드 포함)
├── LAVAEvents.uasset
├── LocalScript_3.uasset (2,814 bytes - 분석 대상)
└── ...
```

### 1.2 버전 정보
| 필드 | 값 | 설명 |
|------|-----|------|
| LegacyFileVersion | -8 | UE5 이상 |
| FileVersionUE4 | 522 | UE4.27 기준 |
| FileVersionUE5 | 1009 | UE5.3~5.4 |

---

## 2. uasset 바이너리 구조 (LuaCode 타입)

### 2.1 파일 레이아웃
```
┌─────────────────────────────────────┐
│ FPackageFileSummary (헤더)          │ 0x000 ~ 0x160
├─────────────────────────────────────┤
│ Name Table (16개 항목)              │ 0x161 ~ 0x2BA
├─────────────────────────────────────┤
│ GatherableTextData                  │ 0x2BB ~ 0x52E
├─────────────────────────────────────┤
│ Import Table (6개 항목)             │ 0x52F ~ 0x61E
├─────────────────────────────────────┤
│ Export Table (3개 항목)             │ 0x61F ~ 0x73E
├─────────────────────────────────────┤
│ DependsOffset 데이터                │ 0x73F ~ 0x800
├─────────────────────────────────────┤
│ Export Data (실제 객체 데이터)       │ 0x801 ~ 끝
│ ├── Export[0]: AssetImportData      │
│ ├── Export[1]: LuaCode (Lua 포함)   │ ← Lua 코드 위치
│ └── Export[2]: PackageMetaData      │
└─────────────────────────────────────┘
```

### 2.2 FPackageFileSummary 구조

```python
# LocalScript_3.uasset 기준 (FileVersionUE4=522, FileVersionUE5=1009)

offset  size  field                          value/example
------  ----  -----                          -------------
0x0000  4     Tag                            0x9E2A83C1 (매직 넘버)
0x0004  4     LegacyFileVersion              -8
0x0008  4     LegacyUE3Version               864
0x000C  4     FileVersionUE4                 522
0x0010  4     FileVersionUE5                 1009
0x0014  4     FileVersionLicenseeUE4         0
0x0018  4     CustomVersionCount             3
0x001C  60    CustomVersions                 (3 * 20 bytes)
0x0058  4     TotalHeaderSize                2049
0x005C  var   PackageName (FString)          "/User/Lua/LocalScript_3"
       4     PackageFlags                   0x00040000
       4     NameCount                      16
       4     NameOffset                     353 (0x161)
       4     SoftObjectPathsCount           0  (UE5 >= 1006)
       4     SoftObjectPathsOffset          699
       var   LocalizationId (FString)       "0D8288A091314BA2..." (UE4 >= 518)
       4     GatherableTextDataCount        1  (UE4 >= 459)
       4     GatherableTextDataOffset       699
       4     ExportCount                    3
       4     ExportOffset                   1567 (0x61F)
       4     ImportCount                    6
       4     ImportOffset                   1327 (0x52F)
       4     DependsOffset                  1855 (0x73F)
       4     SoftPackageReferencesCount     0  (UE4 >= 384)
       4     SoftPackageReferencesOffset    1867
       4     SearchableNamesOffset          1867 (UE4 >= 510)
       4     ThumbnailTableOffset           0
       16    Guid                           (FGuid)
       16    PersistentGuid                 (UE4 >= 518)
       4     GenerationCount                1
       8     Generations[0]                 ExportCount=3, NameCount=16
       10    SavedByEngineVersion           0.0.0 (FEngineVersion)
       10    CompatibleWithEngineVersion    0.0.0
       4     CompressionFlags               0
       4     CompressedChunksCount          0
       4     PackageSource                  (hash)
       4     AdditionalPackagesToCookCount  0
       4     AssetRegistryDataOffset        1871
       8     BulkDataStartOffset            2762
       4     WorldTileInfoDataOffset        0  (UE4 >= 433)
       4     ChunkIDCount                   0  (UE4 >= 466)
       4     PreloadDependencyCount         -1
       4     PreloadDependencyOffset        2049
       4     NamesReferencedFromExportData  6  (UE5 >= 1003)
```

### 2.3 Name Table 구조

```python
# FNameEntry = FString + Hash(4 bytes)

# LocalScript_3.uasset Name Table (16개)
Index  Name
-----  ----
0      "AssetImportData"
1      "Code"
2      "None"
3      "ObjectProperty"
4      "PackageLocalizationNamespace"
5      "TextProperty"
6      "/Script/CoreUObject"
7      "/Script/Engine"
8      "/Script/LuaMachine"
9      "/User/Lua/LocalScript"        # ← 스크립트 경로 (변경 필요)
10     "Class"
11     "LocalScript"                  # ← 스크립트 이름 (변경 필요)
12     "LuaCode"
13     "MetaData"
14     "Package"
15     "PackageMetaData"
```

**FString 인코딩**:
- Length > 0: UTF-8 (length bytes, null terminator 포함)
- Length < 0: UTF-16-LE (abs(length) * 2 bytes)
- Length == 0: 빈 문자열

```python
def read_fstring(data, pos):
    length = struct.unpack('<i', data[pos:pos+4])[0]
    pos += 4
    if length == 0:
        return "", pos
    elif length > 0:
        s = data[pos:pos+length-1].decode('utf-8')
        return s, pos + length
    else:
        char_count = abs(length)
        s = data[pos:pos+char_count*2].decode('utf-16-le').rstrip('\x00')
        return s, pos + char_count * 2

def write_fstring(s, encoding='utf-8'):
    if encoding == 'utf-8':
        encoded = s.encode('utf-8') + b'\x00'
        return struct.pack('<i', len(encoded)) + encoded
    else:  # utf-16
        encoded = s.encode('utf-16-le') + b'\x00\x00'
        return struct.pack('<i', -(len(encoded)//2)) + encoded
```

### 2.4 Import Table 구조

```python
# FObjectImport (40 bytes per entry, UE4 >= 516, UE5 >= 1005)

offset  size  field           description
------  ----  -----           -----------
0       8     ClassPackage    FName (index + number)
8       8     ClassName       FName
16      4     OuterIndex      FPackageIndex (negative = Import)
20      8     ObjectName      FName
28      8     PackageName     FName (UE4 >= 516)
36      4     bImportOptional Bool (UE5 >= 1005)
```

**LocalScript_3.uasset Import Table (6개)**:
```
[0] /Script/CoreUObject.Class -> MetaData (outer: -4)
[1] /Script/CoreUObject.Class -> AssetImportData (outer: -5)
[2] /Script/LuaMachine.LuaCode (outer: -6)  # ← LuaCode 클래스
[3] /Script/CoreUObject.Package -> /Script/CoreUObject
[4] /Script/CoreUObject.Package -> /Script/Engine
[5] /Script/CoreUObject.Package -> /Script/LuaMachine
```

### 2.5 Export Table 구조

```python
# FObjectExport (96 bytes per entry)

offset  size  field                      description
------  ----  -----                      -----------
0       4     ClassIndex                 FPackageIndex (negative = Import)
4       4     SuperIndex                 FPackageIndex
8       4     TemplateIndex              FPackageIndex (UE4 >= 424)
12      4     OuterIndex                 FPackageIndex
16      8     ObjectName                 FName
24      4     ObjectFlags                EObjectFlags
28      8     SerialSize                 int64 (UE4 >= 390)
36      8     SerialOffset               int64
44      4     bForcedExport              Bool
48      4     bNotForClient              Bool
52      4     bNotForServer              Bool
56      4     bIsInheritedInstance       Bool (UE5 >= 1004)
60      4     PackageFlags               uint32
64      4     bNotAlwaysLoadedForEditor  Bool (UE4 >= 473)
68      4     bIsAsset                   Bool (UE4 >= 489)
72      4     bGeneratePublicHash        Bool (UE5 >= 1005)
76      4     FirstExportDependency      int32 (UE4 >= 507)
80      4     SerializationBeforeSerDeps int32
84      4     CreateBeforeSerDeps        int32
88      4     SerializationBeforeCreate  int32
92      4     CreateBeforeCreateDeps     int32
```

**LocalScript_3.uasset Export Table (3개)**:
```
[0] AssetImportData  - SerialOffset: 2049, Size: 19
[1] LocalScript      - SerialOffset: 2068, Size: 629  ← Lua 코드 포함
[2] PackageMetaData  - SerialOffset: 2697, Size: 65
```

### 2.6 Export Data - LuaCode 구조

```
Export[1] (LuaCode) @ 0x814, Size: 629 bytes
├── Property: Code (TextProperty)
│   ├── Name: "Code" (FName)
│   ├── Type: "TextProperty" (FName)
│   ├── Size: 563
│   ├── ArrayIndex: 0
│   ├── HasPropertyGuid: 0
│   └── Value: FText
│       ├── Flags: 0x00000000
│       ├── HistoryType: 0 (NONE)
│       ├── Unknown: 0, 1, 0
│       ├── SourceGuid: "5AD5F014486FBA31438033A0F341EBD0"
│       └── CultureInvariantString: FString (Lua 코드)
├── Property: AssetImportData (ObjectProperty)
│   └── Value: 1 (Export[0] 참조)
└── Property: None (End marker)
```

**Lua 코드 위치 계산**:
```python
# SerialOffset + FText 오프셋 = Lua FString 위치
# 0x814 (Export start) + 0x4C (FText 내부 오프셋) = 0x860

---

## 3. umap 바이너리 구조

### 3.1 umap에서 Lua 스크립트 참조 방식

umap은 Import Table을 통해 외부 Lua 스크립트를 참조합니다.

```
Import Table 구조 (Lua 스크립트 참조)
├── Import[728]: Package "/User/Lua/CoreLoop"
│   └── Import[73]: LuaCode "CoreLoop" (outer: -729)
├── Import[729]: Package "/User/Lua/LAVAEvents"
│   └── Import[74]: LuaCode "LAVAEvents" (outer: -730)
└── ...
```

### 3.2 Lua 스크립트 등록 구조

새 스크립트를 umap에 등록하려면:

1. **Name Table에 추가**:
   - `/User/Lua/NewScript` (패키지 경로)
   - `NewScript` (스크립트 이름, 이미 있으면 재사용)

2. **Import Table에 2개 항목 추가**:
   ```
   # Package Import
   ClassPackage: /Script/CoreUObject
   ClassName: Package
   OuterIndex: 0
   ObjectName: /User/Lua/NewScript

   # LuaCode Import
   ClassPackage: /Script/LuaMachine
   ClassName: LuaCode
   OuterIndex: -(NewPackageImportIndex+1)
   ObjectName: NewScript
   ```

3. **헤더 오프셋 업데이트**:
   - NameCount += 1 (또는 2)
   - ImportCount += 2
   - 이후 모든 오프셋 재계산

---

## 4. 바이너리 수정 방법

### 4.1 uasset Lua 코드 교체

```python
def repack_lua_code(uasset_path, new_lua_code):
    with open(uasset_path, 'rb') as f:
        data = bytearray(f.read())

    # 1. 기존 Lua FString 위치 찾기
    old_lua_offset = find_lua_fstring_offset(data)
    old_length = struct.unpack('<i', data[old_lua_offset:old_lua_offset+4])[0]
    old_fstring_size = 4 + old_length

    # 2. 새 FString 생성
    new_fstring = encode_fstring(new_lua_code, 'utf-8')
    size_delta = len(new_fstring) - old_fstring_size

    # 3. 데이터 교체
    before = data[:old_lua_offset]
    after = data[old_lua_offset + old_fstring_size:]
    data = bytearray(before) + new_fstring + after

    # 4. Export Table의 SerialSize 업데이트
    update_export_serial_size(data, lua_export_idx, size_delta)

    # 5. 이후 Export들의 SerialOffset 업데이트
    update_following_export_offsets(data, lua_export_idx, size_delta)

    return bytes(data)
```

### 4.2 새 uasset 생성 (바닥부터)

```python
def create_luacode_uasset(script_name, lua_code):
    # 1. 고정 상수 정의
    TAG = 0x9E2A83C1
    LEGACY_FILE_VERSION = -8
    FILE_VERSION_UE4 = 522
    FILE_VERSION_UE5 = 1009

    # 2. Name Table 구성
    names = [
        "AssetImportData", "Code", "None", "ObjectProperty",
        "PackageLocalizationNamespace", "TextProperty",
        "/Script/CoreUObject", "/Script/Engine", "/Script/LuaMachine",
        f"/User/Lua/{script_name}",  # Index 9
        "Class", script_name,         # Index 11
        "LuaCode", "MetaData", "Package", "PackageMetaData"
    ]

    # 3. Import Table 구성 (6개 고정)
    imports = [
        # ClassPackage, ClassName, OuterIndex, ObjectName, PackageName
        (6, 10, -4, 13, 2),  # MetaData
        (6, 10, -5, 0, 2),   # AssetImportData
        (8, 12, -6, 12, 2),  # LuaCode
        (6, 14, 0, 6, 2),    # /Script/CoreUObject
        (6, 14, 0, 7, 2),    # /Script/Engine
        (6, 14, 0, 8, 2),    # /Script/LuaMachine
    ]

    # 4. Export Data 구성
    lua_ftext = build_ftext(lua_code)

    # 5. 바이너리 조립
    # ... (상세 구현 필요)
```

### 4.3 umap에 스크립트 등록

```python
def register_to_umap(umap_path, script_name):
    # 1. 기존 데이터 읽기
    with open(umap_path, 'rb') as f:
        data = bytearray(f.read())

    # 2. Name Table에 추가
    package_path = f"/User/Lua/{script_name}"
    new_name_entry = encode_name_entry(package_path)

    # Name Table 끝에 삽입
    name_table_end = find_name_table_end(data)
    data = data[:name_table_end] + new_name_entry + data[name_table_end:]

    # 3. Import Table에 2개 항목 추가
    # Package Import
    # LuaCode Import

    # 4. 모든 오프셋 업데이트
    update_all_offsets(data, name_delta, import_delta)

    return bytes(data)
```

---

## 5. 버전별 조건부 필드

### 5.1 UE4 버전 상수 (주요)
```python
VER_UE4_ADD_STRING_ASSET_REFERENCES_MAP = 384  # SoftPackageReferences
VER_UE4_64BIT_EXPORTMAP_SERIALSIZES = 390      # Export SerialSize/Offset 64-bit
VER_UE4_TemplateIndex_IN_COOKED_EXPORTS = 424  # Export TemplateIndex
VER_UE4_WORLD_LEVEL_INFO = 433                 # WorldTileInfoDataOffset
VER_UE4_ENGINE_VERSION_OBJECT = 444            # FEngineVersion
VER_UE4_SERIALIZE_TEXT_IN_PACKAGES = 459       # GatherableTextData
VER_UE4_CHANGED_CHUNKID_TO_BE_AN_ARRAY = 466   # ChunkIDs array
VER_UE4_LOAD_FOR_EDITOR_GAME = 473             # bNotAlwaysLoaded
VER_UE4_COOKED_ASSETS_IN_EDITOR_SUPPORT = 489  # bIsAsset
VER_UE4_PRELOAD_DEPENDENCIES = 507             # PreloadDependencies
VER_UE4_ADDED_SEARCHABLE_NAMES = 510           # SearchableNamesOffset
VER_UE4_NON_OUTER_PACKAGE_IMPORT = 516         # Import PackageName
VER_UE4_ADDED_PACKAGE_SUMMARY_LOCALIZATION = 518 # LocalizationId, PersistentGuid
```

### 5.2 UE5 버전 상수
```python
UE5_NAMES_REFERENCED_FROM_EXPORT_DATA = 1003   # NamesReferencedFromExportDataCount
UE5_REMOVE_OBJECT_EXPORT_PACKAGE_GUID = 1004   # Export PackageGuid 제거
UE5_TRACK_OBJECT_EXPORT_IS_INHERITED = 1004    # bIsInheritedInstance
UE5_OPTIONAL_RESOURCES = 1005                  # bImportOptional, bGeneratePublicHash
UE5_ADD_SOFTOBJECTPATH_LIST = 1006            # SoftObjectPaths
UE5_DATA_RESOURCES = 1008                      # DataResourceOffset
```

---

## 6. 검증 방법

### 6.1 uasset 검증
```python
def verify_uasset(path):
    parsed = parse_uasset(path)

    # 1. 태그 확인
    assert parsed['tag'] == 0x9E2A83C1

    # 2. Lua 코드 추출 가능한지
    lua_code = extract_lua_code(parsed)
    assert lua_code is not None

    # 3. 재파싱 후 일치 확인
    reparsed = parse_uasset(path)
    assert reparsed['lua_code'] == lua_code
```

### 6.2 umap 검증
```python
def verify_umap_registration(umap_path, script_name):
    scripts = get_lua_scripts_from_umap(umap_path)

    # script_name이 목록에 있는지 확인
    script_names = [s['name'] for s in scripts]
    assert script_name in script_names
```

---

## 7. 참조 자료

- **pyUE4Parse**: UE4/5 uasset 파싱 (Python)
  - `Assets/Objects/FPackageFileSummary.py`: 헤더 구조
  - `Assets/Objects/FObjectExport.py`: Export 구조

- **uasset-parser-py**: 간단한 uasset 파서
  - `structures.py`: 데이터 구조 정의
  - `ue_version.py`: 버전 상수

- **LuaMachine**: 언리얼 Lua 플러그인
  - `Source/LuaMachine/Private/LuaCode.cpp`: LuaCode 직렬화
  - FText를 사용하여 Lua 코드 저장

---

## 8. 예제: LocalScript_3.uasset 전체 구조

```
파일 크기: 2,814 bytes

=== Header (0x000 ~ 0x160) ===
Tag: 0x9E2A83C1
Version: UE4=522, UE5=1009
TotalHeaderSize: 2049
PackageName: "/User/Lua/LocalScript_3"
NameCount: 16, NameOffset: 353
ImportCount: 6, ImportOffset: 1327
ExportCount: 3, ExportOffset: 1567

=== Name Table (0x161 ~ 0x2BA) ===
[0-15] 16개 이름 항목

=== GatherableTextData (0x2BB ~ 0x52E) ===
Localized text 데이터

=== Import Table (0x52F ~ 0x61E) ===
[0-5] 6개 Import (각 40 bytes)

=== Export Table (0x61F ~ 0x73E) ===
[0-2] 3개 Export (각 96 bytes)

=== DependsOffset ~ TotalHeaderSize (0x73F ~ 0x800) ===
의존성 및 기타 헤더 데이터

=== Export Data (0x801 ~ 0xAFE) ===
[0] AssetImportData: 19 bytes
[1] LocalScript (LuaCode): 629 bytes
    ├── Code TextProperty: 563 bytes
    │   └── Lua 코드: 511 chars
    └── AssetImportData ObjectProperty: 4 bytes
[2] PackageMetaData: 65 bytes
```
