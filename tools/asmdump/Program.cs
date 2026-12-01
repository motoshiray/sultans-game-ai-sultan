// 只读：列出 .NET 程序集（MelonLoader 生成的 Il2Cpp 代理）里的类型和成员，不加载、不执行它。
// 用法: asmdump <dll> [类型名正则] [成员名正则]
using System.Collections.Immutable;
using System.Reflection;
using System.Reflection.Metadata;
using System.Reflection.PortableExecutable;
using System.Text.RegularExpressions;

var path = args[0];
var typeRe = args.Length > 1 ? new Regex(args[1]) : null;
var memRe = args.Length > 2 ? new Regex(args[2]) : null;
using var fs = File.OpenRead(path);
using var pe = new PEReader(fs);
var md = pe.GetMetadataReader();
var prov = new Names(md);

string TypeName(TypeDefinitionHandle h)
{
    var t = md.GetTypeDefinition(h);
    var n = md.GetString(t.Name);
    var ns = md.GetString(t.Namespace);
    var decl = t.GetDeclaringType();
    if (!decl.IsNil) return TypeName(decl) + "/" + n;
    return ns.Length > 0 ? ns + "." + n : n;
}

foreach (var th in md.TypeDefinitions)
{
    var t = md.GetTypeDefinition(th);
    var full = TypeName(th);
    if (typeRe != null && !typeRe.IsMatch(full)) continue;
    string bas = t.BaseType.IsNil ? "" : " : " + prov.Handle(t.BaseType);
    var lines = new List<string>();
    foreach (var fh in t.GetFields())
    {
        var f = md.GetFieldDefinition(fh);
        var name = md.GetString(f.Name);
        if (name.StartsWith("NativeFieldInfoPtr_") || name.StartsWith("NativeMethodInfoPtr_")) continue;
        if (memRe != null && !memRe.IsMatch(name)) continue;
        var st = (f.Attributes & FieldAttributes.Static) != 0 ? "static " : "";
        lines.Add($"    field {st}{f.DecodeSignature(prov, null)} {name}");
    }
    foreach (var ph in t.GetProperties())
    {
        var p = md.GetPropertyDefinition(ph);
        var name = md.GetString(p.Name);
        if (memRe != null && !memRe.IsMatch(name)) continue;
        var sig = p.DecodeSignature(prov, null);
        var acc = p.GetAccessors();
        var st = !acc.Getter.IsNil && (md.GetMethodDefinition(acc.Getter).Attributes & MethodAttributes.Static) != 0 ? "static " : "";
        lines.Add($"    prop  {st}{sig.ReturnType} {name}{(acc.Setter.IsNil ? " {get}" : " {get;set}")}");
    }
    foreach (var mh in t.GetMethods())
    {
        var m = md.GetMethodDefinition(mh);
        var name = md.GetString(m.Name);
        if (name.StartsWith("get_") || name.StartsWith("set_") || name == ".cctor") continue;
        if (memRe != null && !memRe.IsMatch(name)) continue;
        var sig = m.DecodeSignature(prov, null);
        var pnames = m.GetParameters().Select(x => md.GetParameter(x)).Where(x => x.SequenceNumber > 0)
            .OrderBy(x => x.SequenceNumber).Select(x => md.GetString(x.Name)).ToList();
        var ps = sig.ParameterTypes.Select((x, i) => x + " " + (i < pnames.Count ? pnames[i] : "")).ToList();
        var st = (m.Attributes & MethodAttributes.Static) != 0 ? "static " : "";
        lines.Add($"    meth  {st}{sig.ReturnType} {name}({string.Join(", ", ps)})");
    }
    if (memRe != null && lines.Count == 0) continue;
    Console.WriteLine(full + bas);
    foreach (var l in lines) Console.WriteLine(l);
}

sealed class Names : ISignatureTypeProvider<string, object>
{
    readonly MetadataReader md;
    public Names(MetadataReader md) { this.md = md; }
    public string Handle(EntityHandle h) => h.Kind switch
    {
        HandleKind.TypeDefinition => GetTypeFromDefinition(md, (TypeDefinitionHandle)h, 0),
        HandleKind.TypeReference => GetTypeFromReference(md, (TypeReferenceHandle)h, 0),
        HandleKind.TypeSpecification => GetTypeFromSpecification(md, null, (TypeSpecificationHandle)h, 0),
        _ => "?"
    };
    public string GetArrayType(string e, ArrayShape s) => e + "[" + new string(',', s.Rank - 1) + "]";
    public string GetByReferenceType(string e) => "ref " + e;
    public string GetFunctionPointerType(MethodSignature<string> s) => "fnptr";
    public string GetGenericInstantiation(string g, ImmutableArray<string> a) => g + "<" + string.Join(",", a) + ">";
    public string GetGenericMethodParameter(object c, int i) => "!!" + i;
    public string GetGenericTypeParameter(object c, int i) => "!" + i;
    public string GetModifiedType(string m, string u, bool r) => u;
    public string GetPinnedType(string e) => e;
    public string GetPointerType(string e) => e + "*";
    public string GetPrimitiveType(PrimitiveTypeCode t) => t.ToString().ToLowerInvariant();
    public string GetSZArrayType(string e) => e + "[]";
    public string GetTypeFromDefinition(MetadataReader r, TypeDefinitionHandle h, byte k) => r.GetString(r.GetTypeDefinition(h).Name);
    public string GetTypeFromReference(MetadataReader r, TypeReferenceHandle h, byte k) => r.GetString(r.GetTypeReference(h).Name);
    public string GetTypeFromSpecification(MetadataReader r, object c, TypeSpecificationHandle h, byte k) => r.GetTypeSpecification(h).DecodeSignature(this, c);
}
