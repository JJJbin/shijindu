#include <Python.h>
#include <mach-o/dyld.h>
#include <limits.h>
#include <libgen.h>

static void check(PyStatus status) {
    if (PyStatus_Exception(status)) Py_ExitStatusException(status);
}
int main(int argc, char **argv) {
    char path[PATH_MAX], real[PATH_MAX], buffer[PATH_MAX];
    uint32_t length=sizeof(path);
    if (_NSGetExecutablePath(path, &length) || !realpath(path, real)) return 1;
    char *base=dirname(dirname(real));
    PyPreConfig pre;
    PyPreConfig_InitIsolatedConfig(&pre);
    pre.utf8_mode=1;
    check(Py_PreInitialize(&pre));
    PyConfig c;
    PyConfig_InitIsolatedConfig(&c);
    c.site_import=0;
    c.write_bytecode=0;
    c.parse_argv=0;
    c.module_search_paths_set=1;
    check(PyConfig_SetBytesArgv(&c,argc,argv));
    const char *paths[]={"Resources/python.zip","Frameworks/modules","Resources/code"};
    for (int i=0; i<3; ++i) {
        if (snprintf(buffer, sizeof buffer, "%s/%s",base,paths[i])>=sizeof buffer) return 1;
        wchar_t *s=Py_DecodeLocale(buffer,NULL);
        if (!s) return 1;
        check(PyWideStringList_Append(&c.module_search_paths,s));
        PyMem_RawFree(s);
    }
    check(PyConfig_SetBytesString(&c,&c.home,base));
    check(PyConfig_SetBytesString(&c,&c.run_module,"desktop"));
    check(Py_InitializeFromConfig(&c));
    PyConfig_Clear(&c);
    return Py_RunMain();
}
