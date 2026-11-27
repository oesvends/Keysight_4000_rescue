// Decompile every function that references the given addresses (args: hex addrs; "depth:N" for callees).
// @category REA
import ghidra.app.script.GhidraScript;
import ghidra.app.decompiler.*;
import ghidra.program.model.address.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.symbol.*;
import java.util.*;

public class RefsTo extends GhidraScript {
    @Override
    public void run() throws Exception {
        int depth = 0;
        Deque<Object[]> work = new ArrayDeque<>();
        for (String a : getScriptArgs()) {
            if (a.startsWith("depth:")) { depth = Integer.parseInt(a.substring(6)); continue; }
            Address t = toAddr(Long.decode(a));
            for (Reference r : getReferencesTo(t)) {
                Function f = getFunctionContaining(r.getFromAddress());
                println("// ref " + t + " <- " + r.getFromAddress() + " in " + (f == null ? "?" : f.getName()));
                if (f != null) work.add(new Object[] { f, 0 });
            }
        }
        DecompInterface dec = new DecompInterface();
        dec.openProgram(currentProgram);
        Set<Address> seen = new HashSet<>();
        while (!work.isEmpty()) {
            Object[] w = work.poll();
            Function f = (Function) w[0];
            int d = (Integer) w[1];
            if (!seen.add(f.getEntryPoint())) continue;
            DecompileResults r = dec.decompileFunction(f, 180, monitor);
            println("// ===== " + f.getName() + " @ " + f.getEntryPoint() + " depth " + d);
            println(r.decompileCompleted() ? r.getDecompiledFunction().getC() : "// failed: " + r.getErrorMessage());
            if (d < depth) for (Function c : f.getCalledFunctions(monitor)) work.add(new Object[] { c, d + 1 });
        }
    }
}
