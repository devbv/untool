# LuaMachine uasset/umap 처리 도구

## 프로젝트 목표
언리얼 에디터를 사용하지 않고 .umap과 .uasset 파일을 직접 수정하여 Lua 스크립트를 외부에서 관리할 수 있도록 하는 도구.

## 핵심 파일
- `luamachine_uasset.py` - 메인 CLI 도구
- `Lua/` - uasset 파일들이 저장되는 폴더 (기본 출력 경로)
- `LAVAVA.umap` - 테스트용 맵 파일 (8개의 Lua 스크립트 참조 포함)
- `reference/uasset-parser-py/` - UE4/5 uasset 파싱 참조 구현

## CLI 사용법

```bash
# uasset에서 Lua 코드 추출
python luamachine_uasset.py extract Lua/LocalScript_3.uasset -o output.lua

# uasset의 Lua 코드 교체
python luamachine_uasset.py replace Lua/LocalScript_3.uasset new_code.lua -o modified.uasset

# 템플릿 기반으로 새 uasset 생성 (Lua/ 폴더에 자동 생성)
python luamachine_uasset.py create my_script.lua Lua/LocalScript_3.uasset

# uasset 정보 파싱
python luamachine_uasset.py parse Lua/LocalScript_3.uasset

# umap에서 Lua 스크립트 목록 조회
python luamachine_uasset.py list-umap LAVAVA.umap
```

## 주요 기술 정보

### uasset 바이너리 구조
- **FPackageFileSummary**: 파일 헤더 (Tag, 버전, 오프셋 정보 등)
- **Name Table**: 문자열 저장소 (FNameEntry - path, hash값)
- **Import/Export Table**: 객체 참조 정보
- **Export Data**: 실제 데이터 (Lua 코드 포함)

### FString 인코딩
- 양수 길이: UTF-8 (length bytes)
- 음수 길이: UTF-16-LE (abs(length) * 2 bytes)
- null terminator 포함

### FolderName
언리얼 내부 가상 경로. 예: `/User/Lua/ScriptName`
- 스크립트 이름이 변경되면 FolderName도 함께 수정 필요
- 길이 변경 시 후속 오프셋들 재계산 필요

### 오프셋 재계산 체인
Name Table 크기 변경 시 다음 필드들 업데이트 필요:
- name_offset, import_offset, export_offset
- depends_offset, soft_package_offset, searchable_names_offset
- thumbnail_offset, asset_registry_offset, bulk_data_offset
- preload_dependency_offset, export_serial_offset

## 개발 규칙

### 파일 생성 위치
**모든 uasset 파일은 `Lua/` 폴더 아래에 생성해야 함** (이것이 규칙)

### 이름 길이 제한
없음 - 템플릿과 다른 길이의 이름도 지원 (오프셋 자동 재계산)

### 검증
생성된 uasset은 항상 재파싱하여 Lua 코드 일치 여부 확인

## 테스트된 시나리오
- [x] 같은 길이 이름: LocalScript_3 (11자) → NewScript_00 (11자)
- [x] 짧은 이름: LocalScript_3 (11자) → TestScript (10자)
- [x] 긴 이름: LocalScript_3 (11자) → MyNewLuaScript (14자)

## 미구현 기능
- [ ] umap에 새 스크립트 등록 (register-umap)
- [ ] umap에서 스크립트 제거 (unregister-umap)
- [ ] 배치 처리

## 중요
- 모든 작업 전에 계획을 history 안에 작성할 것

## 참고 자료
- UE4/5 uasset 형식: `reference/uasset-parser-py/structures.py`
- UE 버전 상수: `reference/uasset-parser-py/ue_version.py`
