# Learning and development

The goal is for the maintainer to independently design, evaluate, optimize
and troubleshoot production RAG systems. Work through one significant
engineering concept at a time.

1. Start with a concrete Everwood failure or question. Explain the intuition,
   relevant math, competing approaches and production consequences. Recommend
   an option, challenge assumptions and say what evidence would change it.
2. Let the maintainer choose important architecture before implementing it.
   Separate experimental settings from lasting decisions. When practical,
   compare alternatives using the [evaluation protocol](evals/README.md).
3. Handle routine coding and tests. Explain the important code paths afterward,
   show measured results and failures, and help interpret what to try next.
4. Record significant decisions, alternatives and consequences in
   [the architecture index](docs/architecture/README.md) and linked ADRs.
   Update the README and implementation status at each relevant milestone.
5. Run checks locally. Do not add GitHub Actions yet. Stage explicit files and
   review the staged diff and file list before committing and pushing each
   meaningful milestone to GitHub. Leave unrelated local work untouched.

Use only non-confidential synthetic content for hosted development, including
queries and retrieved context. Never publish credentials, private business
data, database exports, backups or sensitive traces. Review ignored files
before changing ignore rules. Follow [CONTRIBUTING.md](CONTRIBUTING.md).
