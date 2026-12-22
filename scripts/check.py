"""检查所有 skill 是否符合收录规范。用法：python3 scripts/check.py"""
import sys

from catalog import CatalogError, load_all

try:
    skills = load_all()
except CatalogError as e:
    print("检查未通过：\n" + str(e))
    sys.exit(1)
print(f"检查通过：{len(skills)} 个 skill")
