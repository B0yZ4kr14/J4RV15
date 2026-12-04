"""Packaging for cli-anything-j4rv15.

`cli_anything/` is a PEP 420 namespace package: it has NO `__init__.py`, so
this harness can be installed beside the other CLI-Anything harnesses without
any of them seeing the others.
"""
from pathlib import Path

from setuptools import find_namespace_packages, setup

HERE = Path(__file__).resolve().parent

README = (HERE / "cli_anything" / "j4rv15" / "README.md").read_text(encoding="utf-8")
SKILL = HERE / "cli_anything" / "j4rv15" / "skills" / "SKILL.md"
VERSION = "1.0.0"

setup(
    name="cli-anything-j4rv15",
    version=VERSION,
    description="The J4RV15 assistant on the command line: its tools, its "
                "instructions, its emergency brake and its audit log.",
    long_description=README,
    long_description_content_type="text/markdown",
    author="B0yZ4kr14",
    license="MIT",
    python_requires=">=3.10",
    packages=find_namespace_packages(include=["cli_anything.*"]),
    package_dir={"": "."},
    package_data={
        "cli_anything.j4rv15": ["skills/*.md", "utils/*.py", "core/*.py"],
    },
    include_package_data=True,
    install_requires=[
        "click>=8.0",
    ],
    extras_require={
        "repl": ["prompt_toolkit>=3.0"],
    },
    entry_points={
        "console_scripts": [
            "cli-anything-j4rv15=cli_anything.j4rv15.j4rv15_cli:main",
        ],
    },
    classifiers=[
        "Development Status :: 4 - Beta",
        "Environment :: Console",
        "Intended Audience :: Developers",
        "License :: OSI Approved :: MIT License",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.10",
        "Programming Language :: Python :: 3.11",
        "Programming Language :: Python :: 3.12",
        "Programming Language :: Python :: 3.13",
        "Topic :: Utilities",
    ],
    keywords="j4rv15 assistant cli agent harness wayland",
)
