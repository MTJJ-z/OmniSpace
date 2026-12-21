import { writeFileSync, readFileSync } from "node:fs";
import * as THREE from "../custom_components/quanyu_zhilian/frontend/spatial/three.module.js";
import { buildResidentialStructure } from "../custom_components/quanyu_zhilian/frontend/spatial/residential-structure.js";

const model = JSON.parse(readFileSync(new URL("../custom_components/quanyu_zhilian/data/residential-approval.fixture.json", import.meta.url)));
const shell = new THREE.Group();
buildResidentialStructure(THREE,shell,model.metadata.plan_geometry);
shell.updateMatrixWorld(true);
const data = [];
shell.traverse((node) => {
  if (!node.isMesh || !node.visible) return;
  const coordinates = node.geometry.attributes.position;
  const vertices = [];
  const point = new THREE.Vector3();
  for (let i=0;i<coordinates.count;i++) {
    point.fromBufferAttribute(coordinates,i).applyMatrix4(node.matrixWorld);
    vertices.push([point.x,-point.z,point.y]);
  }
  const indices = node.geometry.index ? [...node.geometry.index.array] : vertices.map((_,i) => i);
  const faces = [];
  for (let i=0;i<indices.length;i+=3) faces.push(indices.slice(i,i+3));
  data.push({ name: node.name, group: node.parent.name, vertices, faces,
    color: [node.material.color.r,node.material.color.g,node.material.color.b,node.material.opacity] });
});
if (!process.argv[2]) throw new Error("Specify an output path for the Blender exchange JSON");
writeFileSync(process.argv[2], JSON.stringify(data));
