"""检查技能指南是否符合约定，并预览各流程会注入什么内容。新增或修改 app/skills 下的指南后运行。

用法：
    python -m scripts.check_skills                    # 校验全部指南
    python -m scripts.check_skills --preview 数据分析师  # 另外预览该岗位在各流程中注入的指南
"""

import argparse
import sys

from app.agent.tools.skills import INJECT_TASKS, guidance_for, load_skills, validate_skills


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=None, help="技能目录，默认 app/skills")
    ap.add_argument("--preview", metavar="JOB_TITLE", help="预览该岗位在各流程中注入的指南")
    args = ap.parse_args()

    skills = load_skills(args.dir)
    for s in skills.values():
        refs = f"，参考资料 {len(s.references)} 份" if s.references else ""
        print(f"- {s.tag}：正文 {len(s.body)} 字{refs}；Agent 可读：{', '.join(s.applies_to) or '无'}；"
              f"注入：{', '.join(f'{k}→{v}' for k, v in s.inject.items()) or '无'}")
    problems = validate_skills(skills)
    if args.preview:
        print(f"\n岗位「{args.preview}」的注入预览：")
        for task in sorted(INJECT_TASKS):
            g = guidance_for(task, job_title=args.preview, directory=args.dir)
            print(f"  {task}: {', '.join(g.used) or '（无）'}（{len(g.text)} 字）")
    if problems:
        print("\n发现问题：")
        for p in problems:
            print(f"  ✗ {p}")
        sys.exit(1)
    print(f"\n{len(skills)} 份指南全部符合约定")


if __name__ == "__main__":
    main()
