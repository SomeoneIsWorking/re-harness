"""A project's own code: its build tree holds only its objects and its binary."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from cppbuild import Refused, ninja
from cppbuild import generated as generated_files
from cppbuild.description import Product, Template
from cppbuild.identity import describe


def fill(template: Template, text: str, description, values: dict[str, str]) -> str:
    """`text` with every `@NAME@` the template or the product names replaced."""
    found = {**values, **template.values}
    if template.json:
        document = json.loads(description.existing(template.json).read_text())
        for name, field in template.fields.items():
            value = document
            for part in field.split("."):
                if not isinstance(value, dict) or part not in value:
                    raise Refused(f"{template.json} has no {field}")
                value = value[part]
            found[name] = str(value)
    for name, value in found.items():
        text = text.replace(f"@{name}@", value)
    return text


class ProductBuild:
    def __init__(self, graph, libraries, toolchain, build: Path, jobs: int, icon: Path | None):
        self._graph = graph
        self._libraries = libraries
        self._toolchain = toolchain
        self._build = build
        self._jobs = jobs
        self._icon = icon

    def run(self, name: str, product: Product) -> tuple[Path, int]:
        """Builds the product; returns its binary and how many sources were compiled."""
        project = self._graph.project
        used = [self._libraries.get(project, library) for library in product.uses]
        directory = self._build / name
        flags = [*product.options, *(f"-D{define}" for define in product.defines), f"-I{generated_files.FOLDER}",
                 *(f"-I{project.existing(include).resolve()}" for include in product.includes)]
        for library in used:
            flags += [flag for flag in library.usage.flags()]
        file = ninja.NinjaFile(self._toolchain)
        made = generated_files.add(file, project, product.generate, directory)
        objects = [file.compile(generated_files.source_path(source) or self._own(source),
                                f"obj/{source.replace('{out}', 'generated')}.o", flags, product.standard, made)
                   for source in product.sources]
        for source in self._templates(product, directory):
            objects.append(file.compile(source, f"obj/generated/{source.name}.o", flags, product.standard, made))
        if self._toolchain.platform == "windows":
            objects += self._resources(file, directory)
        output = self._output(name)
        file.link(str(output), objects, self._link_flags(product, used), self._link_libraries(used))
        file.write(directory)
        output.parent.mkdir(parents=True, exist_ok=True)
        return output, ninja.run(directory, name, self._jobs)

    def _own(self, source: str) -> Path:
        project = self._graph.project
        path = project.existing(source).resolve()
        if path in self._libraries.owned:
            raise Refused(f"{source} belongs to the library {self._libraries.owned[path]}; use the library instead")
        if not path.is_relative_to(project.root):
            raise Refused(f"{source} is outside {project.root}; a project compiles only its own sources")
        return path

    def _templates(self, product: Product, directory: Path) -> list[Path]:
        """Writes the product's and its libraries' templates; returns those that are sources."""
        project = self._graph.project
        work = [(project, template) for template in product.templates]
        for name in product.uses:
            owner, library = self._graph.library(project, name)
            work += [(owner, template) for template in getattr(library, "product", [])]
        sources = []
        for description, template in work:
            values = {**product.values, **{key: describe(project.root if path == "{project}" else
                                                         description.existing(path)) for key, path in
                                           template.describe.items()}}
            path = generated_files.FOLDER / template.output
            ninja.write_if_changed(directory / path, fill(template, description.existing(template.template).read_text(),
                                              description, values))
            if path.suffix in (".c", ".cc", ".cpp"):
                sources.append(path)
        return sources

    def _resources(self, file: ninja.NinjaFile, directory: Path) -> list[str]:
        manifest = self._toolchain.utf8_manifest
        scripts = {"utf8_manifest": (manifest, manifest.with_name("windows_utf8.manifest"))}
        if self._icon:
            scripts["icon"] = (directory / "icon.rc", self._icon)
            ninja.write_if_changed(directory / "icon.rc", f'1 ICON "{self._icon}"\n')
        resources = []
        for name, (script, content) in scripts.items():
            resource = directory / "obj" / f"{name}.res"
            file.generate([resource], [script, content],
                          [self._toolchain.resource_compiler, "-O", "coff", "-o", str(resource), str(script)])
            resources.append(str(resource))
        return resources

    def _output(self, name: str) -> Path:
        if self._toolchain.platform == "android":
            # SDL's Activity loads libmain.so.
            return self._build / "bin" / "libmain.so"
        return self._build / "bin" / f"{name}{self._toolchain.executable_suffix}"

    def _link_flags(self, product: Product, used) -> list[str]:
        flags = [*self._toolchain.target, *self._toolchain.compile_flags, *self._toolchain.link_flags]
        if self._toolchain.platform == "android":
            flags += ["-shared", "-Wl,-soname,libmain.so"]
        elif product.export_symbols and self._toolchain.platform == "linux":
            flags += ["-rdynamic"]
        for library in used:
            flags += [option for option in library.link_options if option not in flags]
        return flags

    def _link_libraries(self, used) -> list[str]:
        items = []
        for library in used:
            items += [item for item in library.link if item not in items]
        return ["-Wl,--start-group", *items, "-Wl,--end-group", *self._toolchain.link_libraries]


def refuse_cmake_tree(build: Path) -> None:
    if (build / "CMakeCache.txt").exists():
        raise Refused(f"{build} is a CMake build tree; name another with --build or remove it")


def disk_use(path: Path) -> int:
    done = subprocess.run(["du", "-sk", str(path)], capture_output=True, text=True, check=True)
    return int(done.stdout.split()[0]) * 1024
