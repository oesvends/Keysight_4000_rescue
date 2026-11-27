// Disassemble, create functions and decompile at the given addresses (args: hex addrs).
// Optional arg "depth:N" also decompiles direct callees up to depth N.
// @category REA
import ghidra.app.script.GhidraScript;
import ghidra.app.decompiler.*;
import ghidra.app.cmd.disassemble.DisassembleCommand;
import ghidra.program.model.address.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.symbol.*;
import java.util.*;

public class DecompileAt extends GhidraScript {
    @Override
    public void run() throws Exception {
        int depth = 0;
        Deque<long[]> work = new ArrayDeque<>();
        for (String a : getScriptArgs()) {
            if (a.startsWith("depth:")) { depth = Integer.parseInt(a.substring(6)); continue; }
            work.add(new long[] { Long.decode(a), 0 });
        }
        DecompInterface dec = new DecompInterface();
        dec.openProgram(currentProgram);
        Set<Long> seen = new HashSet<>();
        while (!work.isEmpty()) {
            long[] w = work.poll();
            if (!seen.add(w[0])) continue;
            Address ad = toAddr(w[0]);
            Function f = getFunctionContaining(ad);
            if (f == null) {
                new DisassembleCommand(ad, null, true).applyTo(currentProgram, monitor);
                f = createFunction(ad, null);
            }
            if (f != null && !seen.add(f.getEntryPoint().getOffset() | (1L << 40))) continue;
            if (f != null) ad = f.getEntryPoint();
            if (f == null) { println("// no function at " + ad); continue; }
            DecompileResults r = dec.decompileFunction(f, 120, monitor);
            println("// ===== " + f.getName() + " @ " + ad + " depth " + w[1]);
            println(r.decompileCompleted() ? r.getDecompiledFunction().getC() : "// failed: " + r.getErrorMessage());
            if (w[1] < depth) {
                for (Function c : f.getCalledFunctions(monitor)) {
                    work.add(new long[] { c.getEntryPoint().getOffset(), w[1] + 1 });
                }
            }
        }
    }
}
