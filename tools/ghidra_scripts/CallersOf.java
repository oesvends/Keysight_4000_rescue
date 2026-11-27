// Decompile callers of the given functions plus the functions themselves.
// @category REA
import ghidra.app.script.GhidraScript;
import ghidra.app.decompiler.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.symbol.*;
import java.util.*;
public class CallersOf extends GhidraScript {
    public void run() throws Exception {
        DecompInterface dec = new DecompInterface(); dec.openProgram(currentProgram);
        Set<Function> todo = new LinkedHashSet<>();
        for (String a : getScriptArgs()) {
            Function f = getFunctionAt(toAddr(Long.decode(a)));
            if (f == null) { println("// no function at " + a); continue; }
            todo.add(f);
            for (Reference r : getReferencesTo(f.getEntryPoint())) {
                Function c = getFunctionContaining(r.getFromAddress());
                println("// call " + f.getName() + " <- " + r.getFromAddress() + " in " + (c == null ? "?" : c.getName()));
                if (c != null) todo.add(c);
            }
        }
        for (Function f : todo) {
            DecompileResults r = dec.decompileFunction(f, 180, monitor);
            println("// ===== " + f.getName() + " @ " + f.getEntryPoint());
            println(r.decompileCompleted() ? r.getDecompiledFunction().getC() : "// failed");
        }
    }
}
