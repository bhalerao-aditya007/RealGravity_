import { useRef, useMemo } from 'react';
import * as THREE from 'three';
import { useFrame, useThree } from '@react-three/fiber';
import { director } from '@/sim/director';
import { buildRig, Rig } from './AgentRig';
import { useStore } from '@/state/store';
import { cameraCtl } from './cameraCtl';

const SHARED_PAUSE_GEO = new THREE.CapsuleGeometry(0.3, 1, 4, 8);
const SHARED_PAUSE_MAT = new THREE.MeshBasicMaterial({ color: 0x888888, transparent: true, opacity: 0.5 });

export function AgentsLayer() {
  const rigs = useRef(new Map<string, Rig>());
  const sceneRef = useRef<THREE.Group>(null);
  const { camera } = useThree();
  const camPos = useMemo(() => new THREE.Vector3(), []);
  const tmpPos = useMemo(() => new THREE.Vector3(), []);

  useFrame((_, dt) => {
    const s = useStore.getState();
    const speed = s.paused ? 0 : s.speed;
    const step = Math.min(dt, 0.05) * speed;
    const sub = Math.max(1, Math.ceil(step / 0.033));
    for (let i = 0; i < sub; i++) director.update(step / sub);

    camera.getWorldPosition(camPos);
    const seen = new Set<string>();
    for (const rt of director.runtimes) {
      if (rt.state === 'gone') continue;
      seen.add(rt.id);
      let rig = rigs.current.get(rt.id);
      if (!rig) {
        rig = buildRig(rt.def.avatar_seed, rt.def.department, rt.def.role);
        rigs.current.set(rt.id, rig);
        sceneRef.current?.add(rig.group);
      }
      
      const isPaused = (s as any).pauseState === 'paused' || s.paused;
      let pauseMesh = rig.group.getObjectByName('pauseOverlay') as THREE.Mesh;
      if (isPaused) {
        if (!pauseMesh) {
          pauseMesh = new THREE.Mesh(SHARED_PAUSE_GEO, SHARED_PAUSE_MAT);
          pauseMesh.name = 'pauseOverlay';
          pauseMesh.position.y = 0.8;
          rig.group.add(pauseMesh);
        }
      } else {
        if (pauseMesh) {
          rig.group.remove(pauseMesh);
        }
      }

      const teamProfile = (s as any).teamProfile || {};
      const avatarTraits = teamProfile.avatarTraits || {};
      if (avatarTraits[rt.id]) {
        rig.applyCustomColors(avatarTraits[rt.id]);
      } else {
        rig.applyCustomColors({});
      }

      const dist = camPos.distanceTo(tmpPos.set(rt.x, 1, rt.z));
      rig.group.visible = dist < Math.max(135, s.settings.lodDist + 95);
      const activity = rt.celebrateT > 0 ? 'celebrate' : rt.activity;
      rig.update(rt.x, rt.z, rt.heading, {
        seated: rt.state === 'seated' || rt.state === 'sitdown' || rt.state === 'standup',
        walkBlend: (rt.state === 'walk' && !isPaused) ? Math.min(1, rt.speed / 0.8) : 0,
        phase: rt.phase, speed: isPaused ? 0 : rt.speed, activity, carry: rt.carry, t: director.time,
      }, isPaused ? 0 : Math.min(dt, 0.05));
    }
    for (const [id, rig] of rigs.current) {
      if (!seen.has(id)) { sceneRef.current?.remove(rig.group); rig.dispose(); rigs.current.delete(id); }
    }
    if (s.followId) {
      const rt = director.rt(s.followId);
      if (rt && rt.state !== 'gone') cameraCtl.follow(s.followId);
    }
  });

  return <group ref={sceneRef} onClick={undefined} />;
}
