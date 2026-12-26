// 일부 게임은 TrackIR.exe 프로세스가 있어야 헤드 트래킹을 켠다.
// 아무 일도 하지 않고, 인자로 받은 GazeCam 프로세스가 끝나면 함께 끝난다.
using System.Diagnostics;

static class Program
{
    static void Main(string[] args)
    {
        try { Process.GetProcessById(int.Parse(args[0])).WaitForExit(); }
        catch { }
    }
}
