using System;
using System.IO;
using UnityEngine;

namespace AlphaClip.Tests
{
    /// <summary>
    /// M7: the keyed mode (a clip shot against a plain screen, keyed with the lookup table the core builds from the sidecar)
    /// and the edge pass. The folder given with -acM7Cases holds clips and, for each picture to draw, a sidecar named
    /// &lt;clip&gt;.&lt;tag&gt;.acmeta.json (core/tests/test_preview.py --write-m7-cases writes it from the same list the WebGL
    /// preview draws). Each case is opened with its sidecar, frame 20 is shown, and with -acDumpDir the output and its
    /// composite over white are written as raw RGBA for test_preview.py to compare with the preview and with the CPU
    /// reference. What is checked here: the sidecar arrives, the output has transparency, and the edge pass never raises alpha.
    /// </summary>
    public static partial class EditModeTests
    {
        private const int M7Frame = 20;

        private static void M7Tests(string casesDir)
        {
            string dumpDir = BatchTests.Arg("-acDumpDir");
            string[] sidecars = Directory.GetFiles(casesDir, "*" + AlphaClipPlayer.SidecarExtension);
            Array.Sort(sidecars, StringComparer.Ordinal);
            Check(sidecars.Length >= 8, "M7: the case folder holds " + sidecars.Length + " cases");
            Material scene = AlphaClipMaterials.CreateUnlit();
            int opened0 = AlphaClipPlayer.NativeOpenCount, closed0 = AlphaClipPlayer.NativeCloseCount;
            try
            {
                foreach (string sidecar in sidecars)
                {
                    // <clip>.<tag>.acmeta.json
                    string stem = Path.GetFileName(sidecar);
                    stem = stem.Substring(0, stem.Length - AlphaClipPlayer.SidecarExtension.Length);
                    int dot = stem.LastIndexOf('.');
                    if (dot <= 0)
                    {
                        Check(false, "M7: the case file name is <clip>.<tag>" + AlphaClipPlayer.SidecarExtension, stem);
                        continue;
                    }
                    string clipName = stem.Substring(0, dot), tag = stem.Substring(dot + 1);
                    string clip = Path.Combine(casesDir, clipName + ".webm");
                    string meta = File.ReadAllText(sidecar);
                    string label = "M7 " + clipName + " [" + tag + "]";
                    var player = NewAlphaPlayer(clip, meta);
                    try
                    {
                        AlphaClipInfo info = player.Info;
                        bool keyed = meta.Contains("\"keyed\"") && meta.Contains("\"alpha_mode\": \"keyed\"");
                        bool edge = tag != "keyed";
                        Check(info.HasAlpha && info.EdgePass == edge && (info.AlphaMode == AlphaClipAlphaMode.Keyed) == keyed &&
                              (!keyed || (info.Premultiplied && !info.HasAlphaPlane)),
                            label + ": the sidecar arrives (" + info.AlphaMode + ", edge pass " + info.EdgePass + ", shrink " + info.EdgeShrink +
                            ", feather " + info.EdgeFeather + ", denoise " + info.EdgeDenoise + ")");
                        Check(AlphaClipTruth.ShowFrame(player, M7Frame), label + ": frame " + M7Frame + " is shown", "last pts " + player.LastPtsUs);
                        int w = player.Output.width, h = player.Output.height;
                        byte[] output = ReadBack(player.Output);
                        int lo = 255, hi = 0;
                        for (int i = 3; i < output.Length; i += 4)
                        {
                            lo = Math.Min(lo, output[i]);
                            hi = Math.Max(hi, output[i]);
                        }
                        Check(lo == 0 && hi == 255, label + ": the output goes from fully transparent to fully opaque", lo + ".." + hi);
                        Dump(dumpDir, clipName + ".f" + M7Frame + "." + tag + ".output", output, w, h);
                        Dump(dumpDir, clipName + ".f" + M7Frame + "." + tag + ".scene", RenderComposite(player.Output, scene, new Color32(255, 255, 255, 255)), w, h);

                        if (edge)
                        {
                            // the same clip without the edge values: the pass may only lower alpha
                            int at = meta.IndexOf("\"edge\"", StringComparison.Ordinal);
                            int end = at < 0 ? -1 : meta.IndexOf('}', at);
                            if (end < 0)
                            {
                                Check(false, label + ": the sidecar has an edge object");
                                continue;
                            }
                            string plainMeta = meta.Substring(0, at) + "\"edge\": {}" + meta.Substring(end + 1);
                            var plain = NewAlphaPlayer(clip, plainMeta);
                            try
                            {
                                AlphaClipTruth.ShowFrame(plain, M7Frame);
                                byte[] before = ReadBack(plain.Output);
                                int raised = 0, lowered = 0;
                                for (int i = 3; i < output.Length; i += 4)
                                {
                                    if (output[i] > before[i]) raised++;
                                    if (output[i] < before[i]) lowered++;
                                }
                                Check(!plain.Info.EdgePass && raised == 0 && lowered > 100,
                                    label + ": the edge pass never raises alpha and lowers it on " + lowered + " pixels", "raised on " + raised);
                            }
                            finally
                            {
                                DestroyPlayer(plain);
                            }
                        }
                    }
                    finally
                    {
                        DestroyPlayer(player);
                    }
                }
            }
            finally
            {
                UnityEngine.Object.DestroyImmediate(scene);
            }
            Check(AlphaClipPlayer.NativeOpenCount - opened0 == AlphaClipPlayer.NativeCloseCount - closed0, "M7: every clip that was opened was closed");
        }
    }
}
